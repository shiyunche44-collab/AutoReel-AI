// 按帧号出单帧图(门禁 B 抽查、调某一刀):只打包一次、只开一个浏览器,逐帧 renderStill。
// 比整片预览再用 ffmpeg 抽帧快得多。由 app/pipeline/edit/studio.py 调用:
//
//   node scripts/still.mjs <job.json>
//   job = {props, public, browser, gl, out_dir, frames: [int], scale, quality}
//
// stdout 每出一帧一行 JSON {frame, path};失败时 stderr 打原因、退出码 1。
import { readFileSync } from "node:fs";
import path from "node:path";
import { bundle } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";

const job = JSON.parse(readFileSync(process.argv[2], "utf-8"));
const inputProps = JSON.parse(readFileSync(job.props, "utf-8"));
const chromiumOptions = job.gl ? { gl: job.gl } : {};

const serveUrl = await bundle({
  entryPoint: path.resolve("src/index.jsx"),
  publicDir: job.public,
  enableCaching: true,
});
const browser = await openBrowser("chrome", { browserExecutable: job.browser, chromiumOptions });
try {
  const composition = await selectComposition({
    serveUrl, id: "Edit", inputProps, puppeteerInstance: browser, browserExecutable: job.browser,
    chromiumOptions, logLevel: "error",
  });
  for (const frame of job.frames) {
    const f = Math.max(0, Math.min(composition.durationInFrames - 1, frame));
    const out = path.join(job.out_dir, `frame_${String(f).padStart(5, "0")}.jpg`);
    await renderStill({
      composition, serveUrl, inputProps, frame: f, output: out, imageFormat: "jpeg",
      jpegQuality: job.quality || 90, scale: job.scale || 1, puppeteerInstance: browser,
      browserExecutable: job.browser, chromiumOptions, overwrite: true, logLevel: "error",
      timeoutInMilliseconds: 90000,
    });
    console.log(JSON.stringify({ frame: f, path: out }));
  }
} finally {
  await browser.close({ silent: true });
}
