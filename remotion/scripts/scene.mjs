// 单拍概念动画用 Remotion 渲(Scene 合成 + src/GsapScene.jsx),替代 HyperFrames CLI。
// 由 app/pipeline/motion.py 调用:
//
//   node scripts/scene.mjs <job.json>
//   job = {work, hf_dist, browser, gl, width, height, fps, duration,
//          out?, crf?, concurrency?,         // 出整段 mp4
//          stills?: [{frame, path}]}         // 或者只出这几帧 PNG(截图 / 回归)
//
// work 是 motion._prepare 准备好的工作目录(index.html + 公用脚本 + 底 + 车图),直接当
// public 目录。渲染前先按 HyperFrames 编译时的做法内嵌字体(同一套字体子集,画面字形一致),
// 写成 work/scene.html,原 index.html 不动。
// stdout:每出一帧 / 一段一行 JSON;失败时 stderr 打原因、退出码 1。
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { bundle } from "@remotion/bundler";
import { openBrowser, renderMedia, renderStill, selectComposition } from "@remotion/renderer";

const job = JSON.parse(readFileSync(process.argv[2], "utf-8"));

const fontModule = async () => {
  const name = readdirSync(job.hf_dist).find((f) => /^deterministicFonts-.*\.js$/.test(f));
  if (!name) throw new Error(`HyperFrames 里找不到字体模块(${job.hf_dist})`);
  return import(pathToFileURL(path.join(job.hf_dist, name)).href);
};

const fonts = await fontModule();
const raw = readFileSync(path.join(job.work, "index.html"), "utf-8");
const quiet = { info() {}, warn(m) { process.stderr.write(`${m}\n`); }, error(m) { process.stderr.write(`${m}\n`); } };
const html = await fonts.injectDeterministicFontFaces(fonts.normalizeSystemFontPrimaryFamilies(raw), {
  logger: quiet, failClosedFontFetch: false,
});
writeFileSync(path.join(job.work, "scene.html"), html, "utf-8");

const inputProps = { src: "scene.html", width: job.width, height: job.height, fps: job.fps, duration: job.duration };
const chromiumOptions = job.gl ? { gl: job.gl } : {};
const serveUrl = await bundle({ entryPoint: path.resolve("src/index.jsx"), publicDir: job.work, enableCaching: true });
const browser = await openBrowser("chrome", { browserExecutable: job.browser, chromiumOptions });
try {
  const composition = await selectComposition({
    serveUrl, id: "Scene", inputProps, puppeteerInstance: browser, browserExecutable: job.browser,
    chromiumOptions, logLevel: "error", timeoutInMilliseconds: 120000,
  });
  if (job.stills) {
    for (const s of job.stills) {
      const f = Math.max(0, Math.min(composition.durationInFrames - 1, s.frame));
      await renderStill({
        composition, serveUrl, inputProps, frame: f, output: s.path, imageFormat: "png",
        puppeteerInstance: browser, browserExecutable: job.browser, chromiumOptions, overwrite: true,
        logLevel: "error", timeoutInMilliseconds: 120000,
      });
      console.log(JSON.stringify({ frame: f, path: s.path }));
    }
  } else {
    const t0 = Date.now();
    await renderMedia({
      composition, serveUrl, inputProps, codec: "h264", crf: job.crf ?? 18, outputLocation: job.out,
      imageFormat: "jpeg", jpegQuality: 95, muted: true, concurrency: job.concurrency ?? null,
      puppeteerInstance: browser, browserExecutable: job.browser, chromiumOptions, overwrite: true,
      logLevel: "error", timeoutInMilliseconds: 120000, pixelFormat: "yuv420p", colorSpace: "bt709",
    });
    console.log(JSON.stringify({ out: job.out, seconds: (Date.now() - t0) / 1000 }));
  }
} finally {
  await browser.close({ silent: true });
}
