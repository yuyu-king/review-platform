"""Build 30 reproducible draft changes in isolated repositories. No human labels are fabricated.

Input upstream checkouts stay untouched. Manifests/probes are evaluator-only, outside Git trees.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANG = "1e455838963a99f7e76e334850c00293262f9573"
PET = "500158f732419217507c7656904b8e6aa1bcc0d6"
LP = "src/main/java/org/apache/commons/lang3/"
PP = "src/main/java/org/springframework/samples/petclinic/owner/"


def mutation(file, old, new, title, trigger, level="file"):
    return dict(path=file, old=old, new=new, title=title, trigger=trigger, context_level=level)


LANG_CASES = [
    mutation(LP+"StringUtils.java", "return cs == null || cs.length() == 0;", "return cs.length() == 0;",
             "空字符串判断失去 null 保护", "StringUtils.isEmpty(null) 原本返回 true，现在抛出 NPE", "repo"),
    mutation(LP+"StringUtils.java", "return Objects.toString(str, EMPTY);", "return str.toString();",
             "默认字符串无法处理 null", "StringUtils.defaultString(null) 原本返回空串，现在抛出 NPE"),
    mutation(LP+"StringUtils.java", "return Objects.toString(str, nullDefault);", "return Objects.toString(str, EMPTY);",
             "忽略调用方提供的默认值", "StringUtils.defaultString(null, \"fallback\") 应返回 fallback"),
    mutation(LP+"StringUtils.java", "return Strings.CI.equals(cs1, cs2);", "return Strings.CS.equals(cs1, cs2);",
             "忽略大小写比较退化为区分大小写", "equalsIgnoreCase(\"a\", \"A\") 应为 true", "repo"),
    mutation(LP+"StringUtils.java", "if (!Character.isWhitespace(cs.charAt(i)))", "if (cs.charAt(i) != ' ')",
             "空白判断遗漏制表符", "isBlank(\"\\t\") 应为 true", "repo"),
    mutation(LP+"StringUtils.java", "start = str.length() + start; // remember start is negative", "start = -start; // relative offset",
             "负数截取起点语义改变", "substring(\"abcd\", -1) 应返回 d，不能返回 bcd"),
    mutation(LP+"StringUtils.java", "if (start > str.length()) {\n            return EMPTY;\n        }", "if (start > str.length()) {\n            start = str.length() - 1;\n        }",
             "越界截取返回最后一个字符", "substring(\"abc\", 9) 应为空串"),
    mutation(LP+"math/NumberUtils.java", "public static int toInt(final String str) {\n        return toInt(str, 0);",
             "public static int toInt(final String str) {\n        return toInt(str, 1);",
             "无效整数的默认值改变", "NumberUtils.toInt(\"invalid\") 应为 0", "repo"),
    mutation(LP+"math/NumberUtils.java", "return Integer.parseInt(str);", "return (int) Long.parseLong(str);",
             "超出 int 范围的数值发生截断", "toInt(\"2147483648\", 7) 应返回 7，不能截断成负数", "repo")
]
PET_CASES = [
    mutation(PP+"Owner.java", "return this.pets;", "return new ArrayList<>(this.pets);",
             "宠物集合修改不再写回实体", "Owner.addPet 调用 getPets().add；返回副本会丢失新增宠物", "repo"),
    mutation(PP+"Owner.java", "if (pet == null) {\n\t\t\treturn;\n\t\t}", "if (pet == null) {\n\t\t\tgetPets().add(pet);\n\t\t\treturn;\n\t\t}",
             "空宠物进入集合破坏后续遍历", "addPet(null) 后 getPet 会解引用空元素", "repo"),
    mutation(PP+"Owner.java", "Objects.equals(compId, id)", "compId == id",
             "宠物 ID 比较依赖 Integer 对象身份", "相同且不在整数缓存内的 ID 无法匹配，影响访视新增", "repo"),
    mutation(PP+"Owner.java", "compName.equalsIgnoreCase(name)", "compName.equals(name)",
             "忽略大小写的重名保护失效", "已有 Leo 时查询 leo 不再匹配，影响新增宠物校验", "repo"),
    mutation(PP+"Owner.java", "if (!ignoreNew || !pet.isNew())", "if (ignoreNew || !pet.isNew())",
             "ignoreNew 参数语义反转", "新宠物会参与应忽略新实体的重名判断；正常 getPet 却忽略新宠物", "repo"),
    mutation(PP+"Pet.java", "getVisits().add(visit);", "getVisits().clear();\n\t\tgetVisits().add(visit);",
             "添加访视删除历史访视", "同一宠物第二次 addVisit 后第一次访视从集合消失", "repo"),
    mutation(PP+"PetValidator.java", "if (!StringUtils.hasText(name))", "if (name == null)",
             "空白宠物名称绕过校验", "空字符串或空格名称不再产生 required 错误", "repo"),
    mutation(PP+"PetValidator.java", "if (pet.isNew() && pet.getType() == null)", "if (!pet.isNew() && pet.getType() == null)",
             "新宠物缺少类型不再被拒绝", "新建宠物且 type 为 null 时不再报告 required", "repo"),
    mutation(PP+"PetValidator.java", "return Pet.class.isAssignableFrom(clazz);", "return clazz.isAssignableFrom(Pet.class);",
             "验证器类型匹配方向颠倒", "Pet 子类被拒绝而 Object 被接受，validate 内的强制转换可能失败", "repo"),
    mutation(PP+"OwnerController.java", "PageRequest.of(validatedPage - 1, pageSize)", "PageRequest.of(validatedPage, pageSize)",
             "页码从一基转换为零基时偏移错误", "请求第一页时查询第二页，遗漏前五个 Owner", "repo")
]


def git(repo, *args, data=None, env=None):
    result = subprocess.run(["git", "-c", "core.hooksPath=", "-c", "commit.gpgSign=false", "-C", str(repo), *args],
                            input=data, capture_output=True, env=env, check=True)
    return result.stdout.decode("utf-8")


def create_mutant(repo, base, case, number):
    original = git(repo, "show", base+":"+case["path"])
    scope_start = 0
    if case.get("scope"):
        scope_start = original.index(case["scope"])
    scope_end = original.find("\n    public static", scope_start+1) if case.get("scope") else len(original)
    if scope_end < 0: scope_end = len(original)
    segment = original[scope_start:scope_end]
    if segment.count(case["old"]) != 1:
        raise ValueError(f"Mutation anchor is not unique: {case['title']}")
    position = scope_start + segment.index(case["old"])
    changed = original[:position] + case["new"] + original[position+len(case["old"]):]
    index = (repo / ".git" / "reviewlab-benchmark-index").resolve()
    env = {**os.environ, "GIT_INDEX_FILE": str(index), "GIT_AUTHOR_NAME": "ReviewLab Fixture",
           "GIT_COMMITTER_NAME": "ReviewLab Fixture", "GIT_AUTHOR_EMAIL": "fixture@localhost",
           "GIT_COMMITTER_EMAIL": "fixture@localhost", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
           "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00"}
    git(repo, "read-tree", base, env=env)
    blob = git(repo, "hash-object", "-w", "--stdin", data=changed.encode("utf-8")).strip()
    git(repo, "update-index", "--add", "--cacheinfo", "100644,"+blob+","+case["path"], env=env)
    tree = git(repo, "write-tree", env=env).strip()
    head = git(repo, "commit-tree", tree, "-p", base, "-m", f"Change {number:02}", env=env).strip()
    git(repo, "update-ref", f"refs/heads/codex/benchmark-{number:02}", head)
    line = original[:position].count("\n")+1
    return head, line


def prepare(root, lang, pet):
    LANG_CASES[4]["scope"] = "public static boolean isBlank(final CharSequence cs)"
    LANG_CASES[5]["scope"] = "public static String substring(final String str, int start)"
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, source, base, definitions in (("commons-lang", lang, LANG, LANG_CASES),
                                             ("spring-petclinic", pet, PET, PET_CASES)):
        repo = root / name
        if not repo.exists():
            subprocess.run(["git", "clone", "--shared", "--no-checkout", str(source.resolve()), str(repo)], check=True)
        git(repo, "rev-parse", base+"^{commit}")
        cases = []
        if name == "commons-lang":
            cases.append({"base_commit": "37cb5a4901a6e794ec9e5b841e8553f225a8a3cc", "head_commit": "65970408668e105fc880cb8e79e645085df7cd3b",
                          "path": LP+"reflect/MethodUtils.java", "line": 236, "title": "继承的方法选择接口声明而非父类实现",
                          "trigger": "Child 继承 Parent 实现接口方法时，getMatchingMethod 应返回 Parent 声明", "context_level": "repo",
                          "provenance": "historical_introduction", "issue": "LANG-1778"})
        for case in definitions:
            head, line = create_mutant(repo, base, case, len(cases)+1)
            cases.append({**case, "base_commit": base, "head_commit": head, "line": line, "provenance": "injected"})
        for i, case in enumerate(cases):
            split = "development" if i < 6 else "holdout"
            group = name+"-root-"+str(i+1)
            finding = {"path": case["path"], "side": "head", "start_line": case["line"], "end_line": case["line"],
                       "title": case["title"], "description": case["trigger"], "category": "correctness", "severity": "medium",
                       "context_level": case["context_level"], "evidence": []}
            rows.append({"case_id": group+"-positive", "title": name+" case "+str(i+1), "repository_path": str(repo.resolve()),
                         "base_commit": case["base_commit"], "head_commit": case["head_commit"], "comparison_mode": "direct",
                         "benchmark": {"root_cause_group": group, "split": split, "provenance": case["provenance"],
                                       "role": "defect", "human_review_status": "pending", "validation_status": "not_executed"},
                         "proposed_references": [finding]})
            if i in (0, 1, 2, 3, 6):
                # Reverse the exact introducing patch. It is a target-defect control, not a clean-code claim.
                rows.append({"case_id": group+"-control", "title": name+" control "+str(i+1), "repository_path": str(repo.resolve()),
                             "base_commit": case["head_commit"], "head_commit": case["base_commit"], "comparison_mode": "direct",
                             "benchmark": {"root_cause_group": group, "split": split, "provenance": "target_defect_reversal",
                                           "role": "control", "human_review_status": "pending", "validation_status": "not_executed"},
                             "proposed_references": []})
    manifest = {"schema_version": 1, "name": "java-dual-track-v1-draft", "status": "awaiting_human_review",
                "notice": "Proposed defects are not human-confirmed. Controls make no claim of globally defect-free code.", "cases": rows}
    (root/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT/".verification/benchmark-v1")
    parser.add_argument("--commons-lang", type=Path, default=ROOT/".verification/repos/commons-lang")
    parser.add_argument("--petclinic", type=Path, default=ROOT/".verification/repos/spring-petclinic")
    args = parser.parse_args()
    manifest = prepare(args.output, args.commons_lang, args.petclinic)
    print(json.dumps({"manifest": str((args.output/'manifest.json').resolve()), "cases": len(manifest['cases']),
                      "development": sum(c['benchmark']['split']=='development' for c in manifest['cases']),
                      "holdout": sum(c['benchmark']['split']=='holdout' for c in manifest['cases']), "human_review": "pending"}))
