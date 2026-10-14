"""Opt-in container verification. Generated tests are observations, not automatic human labels."""
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .adapters import Cancelled, check_cancel, run_cli, terminate_tree
from .domain import now, parse_json, require, uid
from .strategies import obj, STRING, validate_schema

PROBE_SCHEMA = obj({"source": STRING, "reason": STRING})
RUNNER = r'''
import json, pathlib, shutil, subprocess, sys
work=pathlib.Path('/work'); source=work/'source'
shutil.copytree('/source',source)
probe=work/'ReviewLabProbe.java'; shutil.copyfile('/runner/ReviewLabProbe.java',probe)
classes=work/'classes'; classes.mkdir()
roots=[str(p) for p in source.rglob('java') if p.is_dir() and str(p).endswith('/src/main/java')]
if not roots: roots=[str(source)]
compiled=subprocess.run(['javac','-encoding','UTF-8','-cp','/opt/reviewlab/dependencies/*','-sourcepath',':'.join(roots),'-d',str(classes),str(probe)],capture_output=True,text=True,timeout=120)
if compiled.returncode:
    print(json.dumps({'status':'incomplete','reason':'compile_failed','log':compiled.stderr[-8000:]}));sys.exit(0)
result=subprocess.run(['java','-Xmx256m','-cp',str(classes)+':/opt/reviewlab/dependencies/*','ReviewLabProbe'],capture_output=True,text=True,timeout=60)
markers=[line.strip() for line in result.stdout.splitlines() if line.strip() in ('REVIEWLAB_HEALTHY','REVIEWLAB_DEFECT')]
status='healthy' if markers==['REVIEWLAB_HEALTHY'] else 'defect' if markers==['REVIEWLAB_DEFECT'] else 'incomplete'
if result.returncode:status='incomplete'
print(json.dumps({'status':status,'exit_code':result.returncode,'log':(result.stdout+result.stderr)[-8000:]}))
'''

EXISTING_TEST_RUNNER = r'''
import json, pathlib, shutil, subprocess, xml.etree.ElementTree as ET
source=pathlib.Path('/work/source'); shutil.copytree('/source',source)
if not (source/'pom.xml').is_file():
    print(json.dumps({'status':'incomplete','reason':'Maven pom.xml not found'}));raise SystemExit()
result=subprocess.run(['mvn','-o','-B','-Dmaven.repo.local=/opt/reviewlab/m2','test'],cwd=source,capture_output=True,text=True,timeout=240)
tests=0; failed=[]
for report in source.glob('**/target/surefire-reports/TEST-*.xml'):
    for case in ET.parse(report).getroot().iter('testcase'):
        if case.find('skipped') is not None:continue
        tests+=1
        if case.find('failure') is not None or case.find('error') is not None:
            failed.append(case.get('classname','')+'.'+case.get('name',''))
status='defect' if failed else 'healthy' if tests and result.returncode==0 else 'incomplete'
print(json.dumps({'status':status,'test_count':tests,'failed_tests':failed,'log':(result.stdout+result.stderr)[-8000:]}))
'''


class VerificationWorker:
    def __init__(self, store, repositories, reviews):
        self.store, self.repositories, self.reviews = store, repositories, reviews
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reviewlab-verify")
        self.events = {}
        self.lock = threading.Lock()

    def availability(self):
        image = os.environ.get("REVIEWLAB_VERIFICATION_IMAGE", "")
        if not re.fullmatch(r"[a-zA-Z0-9./_:-]+@sha256:[a-f0-9]{64}", image):
            return {"ready": False, "reason": "未配置固定 digest 的验证镜像，执行验证保持禁用。"}
        try:
            check = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=5)
            if check.returncode:
                return {"ready": False, "reason": "Docker 服务或固定验证镜像不可用。"}
        except (OSError, subprocess.TimeoutExpired):
            return {"ready": False, "reason": "Docker 服务不可用。"}
        return {"ready": True, "image": image}

    def create(self, run_id, finding_id, mode="probe"):
        require(mode in ("probe", "existing_tests"), "验证模式不支持")
        status = self.availability()
        require(status["ready"], status.get("reason", "验证不可用"))
        run = self.store.get("runs", run_id)
        require(run["status"] == "succeeded", "只能验证已完成审查中的问题")
        finding = next((f for f in run["findings"] if f["id"] == finding_id), None)
        require(finding is not None, "问题不属于该运行")
        require(mode == "existing_tests" or run["reviewer_snapshot"]["config"]["kind"] in ("codex_cli", "claude_cli"), "验证测试生成仅支持 CLI")
        record = {"id": uid("verification"), "review_run_id": run_id, "finding_id": finding_id,
                  "status": "queued", "mode": mode, "image": status["image"], "created_at": now(), "results": {}}
        with self.lock:
            self.events[record["id"]] = threading.Event()
            self.store.put("verifications", record)
            self.pool.submit(self.perform, record["id"])
        return record

    @staticmethod
    def command(image, source, runner, name):
        return ["docker", "run", "--rm", "--name", name, "--network", "none", "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "512m", "--cpus", "1",
                "--user", "65534:65534", "--tmpfs", "/work:rw,exec,size=256m,mode=1777", "--tmpfs", "/tmp:rw,size=64m,mode=1777",
                "--mount", f"type=bind,source={source.resolve()},target=/source,readonly",
                "--mount", f"type=bind,source={runner.resolve()},target=/runner,readonly",
                "--entrypoint", "python3", image, "/runner/verify.py"]

    def perform(self, key):
        event = self.events[key]
        record = self.store.get("verifications", key)
        run = self.store.get("runs", record["review_run_id"])
        finding = next(f for f in run["findings"] if f["id"] == record["finding_id"])
        change = self.store.get("changes", run["change_id"])
        artifact = self.store.root / "verifications" / key
        artifact.mkdir(parents=True)
        deadline = time.monotonic()+600
        def emit(item):
            with (artifact/"trace.jsonl").open("a", encoding="utf-8") as out:
                out.write(self.reviews.redact(json.dumps(item, ensure_ascii=False))+"\n")
        try:
            check_cancel(event, deadline)
            self.store.update("verifications", key, {"status": "running", "started_at": now()})
            self.repositories.verify(change)
            with tempfile.TemporaryDirectory(prefix="verification-", dir=artifact) as temporary:
                workspace = Path(temporary)
                runner = workspace/"runner"
                runner.mkdir()
                if record.get("mode") == "existing_tests":
                    self.repositories.unpack(change, workspace/"input")
                    (runner/"verify.py").write_text(EXISTING_TEST_RUNNER, encoding="utf-8")
                else:
                    config = {**run["reviewer_snapshot"]["config"], "_output_schema": PROBE_SCHEMA,
                        "_task_prompt": """根据候选问题生成独立 Java 最小复现，输出 source 和 reason。
    代码必须声明 public class ReviewLabProbe，main 中针对同一个输入调用项目真实代码并检查明确的期望行为。
    正常行为只打印 REVIEWLAB_HEALTHY，确实观察到候选描述的错误行为只打印 REVIEWLAB_DEFECT。
    编译或环境失败不是缺陷证据。必须适用于 Base 和 Head，不能按版本、文件内容或路径伪造检测结果。
    只读快照，不可读取参考答案，不可执行命令。不能模拟或重写待测实现。
    以下 finding 是待核验假设，不是事实：\n""" + json.dumps(finding, ensure_ascii=False) +
                        "\n输出 Schema:\n" + json.dumps(PROBE_SCHEMA)}
                    generated = run_cli(config, change, self.repositories, workspace/"input", artifact/"generation", event,
                                        min(deadline, time.monotonic()+240), emit)
                    probe = parse_json(generated["raw"])
                    validate_schema(probe, PROBE_SCHEMA)
                    require("class ReviewLabProbe" in probe["source"] and len(probe["source"]) <= 20000, "测试源文件格式不正确")
                    (runner/"ReviewLabProbe.java").write_text(probe["source"], encoding="utf-8")
                    (runner/"verify.py").write_text(RUNNER, encoding="utf-8")
                    self.store.update("verifications", key, {"probe": json.loads(self.reviews.redact(json.dumps(probe))),
                                                             "generation_usage": generated["usage"]})
                results = {}
                for side in ("base", "head"):
                    check_cancel(event, deadline)
                    name = "reviewlab-"+key+"-"+side
                    with (artifact/(side+".log")).open("wb") as log:
                        process = subprocess.Popen(self.command(record["image"], workspace/"input"/side, runner, name),
                            stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                            start_new_session=os.name != "nt")
                        try:
                            while process.poll() is None:
                                check_cancel(event, deadline)
                                time.sleep(.2)
                        finally:
                            try:
                                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
                            finally:
                                if process.poll() is None: terminate_tree(process)
                                process.wait(timeout=10)
                    raw = (artifact/(side+".log")).read_text(encoding="utf-8", errors="replace")
                    try:
                        result = json.loads(raw.strip().splitlines()[-1])
                        require(result.get("status") in ("healthy", "defect", "incomplete"), "验证输出不合法")
                    except (ValueError, IndexError, AttributeError):
                        result = {"status": "incomplete", "reason": "runtime_failed"}
                    if process.returncode:
                        result = {"status": "incomplete", "reason": "container_failed"}
                    results[side] = json.loads(self.reviews.redact(json.dumps(result)))
                    self.store.update("verifications", key, {"results": results})
                state = "observed_regression" if results["base"]["status"] == "healthy" and results["head"]["status"] == "defect" else "inconclusive"
                if any(result["status"] == "incomplete" for result in results.values()):
                    state = "incomplete"
                self.store.update("verifications", key, {"status": state, "note": "测试失败与候选问题的因果关系仍需人工检查；未自动修改 Finding 或参考答案。"})
        except Exception as exc:
            self.store.update("verifications", key, {"status": "cancelled" if isinstance(exc, Cancelled) else "incomplete",
                                                     "error": self.reviews.redact(str(exc))[:2000]})
        finally:
            self.store.update("verifications", key, {"finished_at": now()})
            with self.lock: self.events.pop(key, None)

    def cancel(self, key):
        with self.lock:
            require(key in self.events, "验证任务已经结束")
            self.events[key].set()
        return self.store.update("verifications", key, {"cancel_requested": True})

    def close(self):
        with self.lock:
            for event in self.events.values(): event.set()
        self.pool.shutdown(wait=True)
