import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

function base({ size = 14, strokeWidth = 2, ...rest }: IconProps) {
  return {
    width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
    strokeWidth, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true, ...rest,
  };
}

export const IconCheck = (p: IconProps) => <svg {...base({ strokeWidth: 2.6, ...p })}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>;
export const IconLock = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>;
export const IconAlert = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><path d="M12 8v5M12 16.5v.5" /><circle cx="12" cy="12" r="9" /></svg>;
export const IconCircle = (p: IconProps) => <svg {...base({ strokeWidth: 2.4, ...p })}><circle cx="12" cy="12" r="7" /></svg>;
export const IconX = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><path d="M6 6l12 12M18 6L6 18" /></svg>;
export const IconBack = (p: IconProps) => <svg {...base({ strokeWidth: 2.4, ...p })}><path d="M19 12H5M11 6l-6 6 6 6" /></svg>;
export const IconChevronUp = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><path d="M6 15l6-6 6 6" /></svg>;
export const IconChevronDown = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><path d="M6 9l6 6 6-6" /></svg>;
export const IconChevronRight = (p: IconProps) => <svg {...base(p)}><path d="M9 6l6 6-6 6" /></svg>;
export const IconBolt = (p: IconProps) => <svg {...base(p)}><path d="M13 3L5 14h6l-1 7 8-11h-6l1-7z" /></svg>;
export const IconBranch = (p: IconProps) => <svg {...base(p)}><path d="M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9" /></svg>;
export const IconPlay = (p: IconProps) => <svg {...base(p)}><path d="M7 4l12 8-12 8V4z" /></svg>;
export const IconPulse = (p: IconProps) => <svg {...base(p)}><path d="M3 12h4l3-8 4 16 3-8h4" /></svg>;
export const IconMic = (p: IconProps) => <svg {...base(p)}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>;
export const IconList = (p: IconProps) => <svg {...base(p)}><path d="M8 6h12M8 12h12M8 18h8M4 6h.01M4 12h.01M4 18h.01" /></svg>;
export const IconPlus = (p: IconProps) => <svg {...base({ strokeWidth: 2.2, ...p })}><path d="M12 5v14M5 12h14" /></svg>;
export const IconScreen = (p: IconProps) => <svg {...base(p)}><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4" /></svg>;
export const IconNote = (p: IconProps) => <svg {...base(p)}><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" /><path d="M14 3v6h6M8 13h8M8 17h5" /></svg>;
export const IconSpinner = (p: IconProps) => <svg {...base({ strokeWidth: 2.6, className: "spin", ...p })}><path d="M21 12a9 9 0 1 1-6.2-8.56" /></svg>;

export function LogoMark({ size = 24 }: { size?: number }) {
  return (
    <span className="logo-mark" style={{ width: size, height: size }}>
      <svg width={size * 0.58} height={size * 0.58} viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" aria-hidden>
        <path d="M4 7h16M4 12h10M4 17h6" />
      </svg>
    </span>
  );
}
