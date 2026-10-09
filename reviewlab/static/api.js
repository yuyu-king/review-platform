let token = "";
export async function connect() {
  const response = await fetch("/api/session", {cache: "no-store"});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "连接失败");
  token = body.data.token;
}
export async function api(path, payload) {
  const response = await fetch("/api/" + path, payload === undefined
    ? {cache: "no-store"}
    : {method: "POST", headers: {"Content-Type": "application/json", "X-ReviewLab-Token": token}, body: JSON.stringify(payload)});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "请求失败");
  return body.data;
}
export function h(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
}
export const percent = value => value == null ? "—" : (value * 100).toFixed(1) + "%";
export const time = value => value ? new Date(value).toLocaleString("zh-CN", {month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}) : "—";
export const short = value => String(value ?? "").slice(-8);
export const find = (data, kind, id) => data[kind]?.find(item => item.id === id);
export const labels = {draft:"待标注", reviewed:"已审核", pending:"待处理", confirmed:"已确认", rejected:"已驳回", uncertain:"存疑", queued:"排队中", running:"运行中", succeeded:"已完成", failed:"失败", timed_out:"超时", cancelled:"已取消", interrupted:"已中断", completed:"已完成", completed_with_errors:"完成 · 有失败", matched:"命中", confirmed_false:"已确认误报", novel_valid:"有效新发现", unresolved:"待裁决", out_of_scope:"范围外", duplicate:"重复报告", correctness:"正确性", security:"安全", performance:"性能", maintainability:"可维护性", critical:"严重", high:"高", medium:"中", low:"低", standalone:"独立 Review", annotation:"AI 预标注", evaluation:"实验 Review", codex_cli:"Codex CLI", claude_cli:"Claude CLI", openai_compatible:"兼容 API", base:"变更前", head:"变更后"};
export const badge = value => '<span class="badge ' + h(value) + '">' + h(labels[value] || value) + '</span>';
export const button = (action, label, extra="", style="secondary") => '<button type="button" class="button '+style+'" data-action="'+h(action)+'" '+extra+'>'+h(label)+'</button>';
