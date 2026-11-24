// 拿 props JSON 文件按 src/schema.mjs 校验:node scripts/check-props.mjs a.json [b.json ...]
// 每个文件输出一行 JSON {file, ok, issues}(issues 最多 10 条);有任何一个不过退出码 1。
import { readFileSync } from "node:fs";
import { editSchema } from "../src/schema.mjs";

let bad = 0;
for (const file of process.argv.slice(2)) {
  const got = editSchema.safeParse(JSON.parse(readFileSync(file, "utf-8")));
  const issues = got.success ? [] : got.error.issues.slice(0, 10)
    .map((i) => `${i.path.join(".")}: ${i.message}`);
  if (!got.success) bad += 1;
  console.log(JSON.stringify({ file, ok: got.success, issues }));
}
process.exit(bad ? 1 : 0);
