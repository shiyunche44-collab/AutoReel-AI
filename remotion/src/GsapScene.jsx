// 概念动画 / 机构动画:把 motion/ 拼好的 HTML 页面(motion.compose_html + 字体内嵌)放进
// iframe,逐帧把页面里的 GSAP 时间线拨到 frame/fps,实拍底 <video> 跟着 seek。
//
// 页面约定(motion/_lib.js 的 HF.boot / HF.register):时间线 paused,注册在
// window.__timelines.main;数字滚动、three.js 画布都挂在时间线的 onUpdate 上,所以拨时间线
// 必须 suppressEvents=false(和 HyperFrames 自己 seek 的方式一样)。
// 页面里不能有按真实时间走的东西(CSS animation / requestAnimationFrame 循环),
// 否则每帧画面不确定 —— motion skill 的写法本来就禁止。
import React, { useCallback, useEffect, useRef, useState } from "react";
import { continueRender, delayRender, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

const LOAD_TIMEOUT = 120000;

const nextPaint = (win) => new Promise((ok) => win.requestAnimationFrame(() => win.requestAnimationFrame(ok)));

const waitFor = async (win, test, ms) => {
  const until = Date.now() + ms;
  while (!test()) {
    if (Date.now() > until) return false;
    await new Promise((ok) => win.setTimeout(ok, 50));
  }
  return true;
};

// 实拍底:按 data-start 换算到视频自己的时间,seek 完等新的一帧真的解出来
const seekVideo = (win, v, t) => new Promise((ok) => {
  const start = parseFloat(v.getAttribute("data-start") || "0") || 0;
  const dur = Number.isFinite(v.duration) ? v.duration : Infinity;
  const target = Math.max(0, Math.min(dur - 0.001, t - start));
  v.pause();
  if (Math.abs(v.currentTime - target) < 0.0005 && v.readyState >= 2) { ok(); return; }
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(() => ok());
    else ok();
    win.setTimeout(ok, 1000);  // 某些帧不回调(seek 到原位),别卡死
  };
  v.addEventListener("seeked", finish, { once: true });
  win.setTimeout(finish, 5000);
  v.currentTime = target;
});

export const GsapScene = ({ src }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const ref = useRef(null);
  const [ready, setReady] = useState(false);
  const [loadHandle] = useState(() => delayRender("概念动画页面加载", { timeoutInMilliseconds: LOAD_TIMEOUT }));

  const onLoad = useCallback(async () => {
    const win = ref.current?.contentWindow;
    const doc = ref.current?.contentDocument;
    if (!win || !doc) return;
    const ok = await waitFor(win, () => win.__timelines && win.__timelines.main, 30000);
    if (!ok) {
      throw new Error(`概念动画页面没有注册时间线(window.__timelines.main):${src}`);
    }
    await doc.fonts.ready;
    await Promise.all([...doc.images].map((im) => (im.complete ? Promise.resolve() : im.decode().catch(() => {}))));
    await Promise.all([...doc.querySelectorAll("video")].map((v) => waitFor(win, () => v.readyState >= 1, 30000)));
    setReady(true);
    continueRender(loadHandle);
  }, [loadHandle, src]);

  useEffect(() => {
    if (!ready) return undefined;
    const win = ref.current.contentWindow;
    const doc = ref.current.contentDocument;
    const handle = delayRender(`概念动画第 ${frame} 帧`);
    let live = true;
    (async () => {
      const t = frame / fps;
      const tl = win.__timelines.main;
      if (typeof tl.totalTime === "function") tl.totalTime(t, false);
      else tl.seek(t, false);
      await Promise.all([...doc.querySelectorAll("video")].map((v) => seekVideo(win, v, t)));
      await nextPaint(win);
      if (live) continueRender(handle);
    })().catch((err) => {
      throw err;
    });
    return () => {
      live = false;
      continueRender(handle);
    };
  }, [frame, fps, ready]);

  return (
    <iframe
      ref={ref}
      src={staticFile(src)}
      onLoad={onLoad}
      title="scene"
      style={{ width, height, border: 0, display: "block", background: "transparent" }}
    />
  );
};
