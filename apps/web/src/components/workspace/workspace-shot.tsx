"use client";

import { useEffect, useRef, useState } from "react";
import { DemoWorkspace } from "./demo-workspace";

const WIDTH = 1280;
const HEIGHT = 780;

/** The demo workspace, scaled to fit its frame. It replays the sample call while on screen; clicks are disabled. */
export function WorkspaceShot() {
  const frame = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.9);
  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    const update = () => setScale(el.clientWidth / WIDTH);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <div ref={frame} className="shot-frame" style={{ aspectRatio: `${WIDTH} / ${HEIGHT}` }}
      role="img" aria-label="The TellSmith live workspace during a call: transcript on the left, quoted requirement cards in the middle, automation preview on the right.">
      <div className="shot-inner" inert aria-hidden style={{ width: WIDTH, height: HEIGHT, transform: `scale(${scale})` }}>
        <DemoWorkspace ambient />
      </div>
    </div>
  );
}
