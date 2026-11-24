import React from "react";
import { registerRoot, Composition } from "remotion";
import { Edit } from "./Edit.jsx";
import { editSchema } from "./schema.mjs";

// 数据由 Python 写进 props(pipeline/edit/render.py)。
// 时长 / 尺寸都由 props 决定;props 结构见 schema.mjs(Studio 里按字段改,渲染前也按它校验)
const meta = ({ props }) => ({
  width: props.width || 1920,
  height: props.height || 1080,
  fps: props.fps || 30,
  durationInFrames: Math.max(1, Math.round((props.duration || 1) * (props.fps || 30))),
});

const Root = () => (
  <>
    <Composition
      id="Edit"
      component={Edit}
      schema={editSchema}
      width={1080}
      height={1920}
      fps={30}
      durationInFrames={30}
      defaultProps={{ width: 1080, height: 1920, fps: 30, duration: 1, title: "",
        clips: [], overlays: [], captions: [], chapters: [] }}
      calculateMetadata={meta}
    />
  </>
);
registerRoot(Root);
