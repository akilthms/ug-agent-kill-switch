// One icon family: 16px grid, 1.5px stroke, round caps. Decorative unless given a label.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 16, children, ...rest }: P) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.5}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...rest}>
      {children}
    </svg>
  );
}

export const IconAgents = (p: P) => <Svg {...p}><rect x="2" y="2.5" width="5" height="5" rx="1.2" /><rect x="9" y="2.5" width="5" height="5" rx="1.2" /><rect x="2" y="9.5" width="5" height="4" rx="1.2" /><rect x="9" y="9.5" width="5" height="4" rx="1.2" /></Svg>;
export const IconLayers = (p: P) => <Svg {...p}><path d="M8 2 14 5 8 8 2 5Z" /><path d="m2 8 6 3 6-3" /><path d="m2 11 6 3 6-3" /></Svg>;
export const IconLedger = (p: P) => <Svg {...p}><path d="M4 2h6l2.5 2.5V14H4Z" /><path d="M6.5 7h4M6.5 9.5h4M6.5 12h2.5" /></Svg>;
export const IconBook = (p: P) => <Svg {...p}><path d="M2.5 3.5c2-1 4-1 5.5.5v9c-1.5-1.5-3.5-1.5-5.5-.5Z" /><path d="M13.5 3.5c-2-1-4-1-5.5.5v9c1.5-1.5 3.5-1.5 5.5-.5Z" /></Svg>;
export const IconPower = (p: P) => <Svg {...p}><path d="M8 2v5.5" /><path d="M4.5 4.2a5 5 0 1 0 7 0" /></Svg>;
export const IconSearch = (p: P) => <Svg {...p}><circle cx="7" cy="7" r="4.5" /><path d="m10.5 10.5 3 3" /></Svg>;
export const IconRefresh = (p: P) => <Svg {...p}><path d="M13 8a5 5 0 1 1-1.5-3.6" /><path d="M13 2.5v3h-3" /></Svg>;
export const IconSun = (p: P) => <Svg {...p}><circle cx="8" cy="8" r="2.8" /><path d="M8 1.5v1.3M8 13.2v1.3M1.5 8h1.3M13.2 8h1.3M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9" /></Svg>;
export const IconMoon = (p: P) => <Svg {...p}><path d="M13 9.5A5.5 5.5 0 0 1 6.5 3a5.5 5.5 0 1 0 6.5 6.5Z" /></Svg>;
export const IconMonitor = (p: P) => <Svg {...p}><rect x="2" y="2.5" width="12" height="8.5" rx="1.2" /><path d="M5.5 14h5M8 11v3" /></Svg>;
export const IconClose = (p: P) => <Svg {...p}><path d="m4 4 8 8M12 4l-8 8" /></Svg>;
export const IconChevron = (p: P) => <Svg {...p}><path d="m6 4 4 4-4 4" /></Svg>;
export const IconUndo = (p: P) => <Svg {...p}><path d="M5 3 2 6l3 3" /><path d="M2 6h7a4.5 4.5 0 0 1 0 9H6" /></Svg>;
export const IconCopy = (p: P) => <Svg {...p}><rect x="5" y="5" width="8.5" height="8.5" rx="1.2" /><path d="M3 10.5V3.8C3 3.3 3.3 3 3.8 3h6.7" /></Svg>;
export const IconAlert = (p: P) => <Svg {...p}><path d="M8 2.2 14.3 13H1.7Z" /><path d="M8 6.5v3M8 11.3v.2" /></Svg>;
export const IconUser = (p: P) => <Svg {...p}><circle cx="8" cy="5.5" r="2.8" /><path d="M2.8 14c.6-2.6 2.7-4 5.2-4s4.6 1.4 5.2 4" /></Svg>;

export const IconStop = (p: P) => <Svg {...p}><path d="M5.5 1.8h5l3.7 3.7v5l-3.7 3.7h-5l-3.7-3.7v-5Z" /><path d="M8 4.8v3.6M8 10.9v.3" /></Svg>;
export const IconLock = (p: P) => <Svg {...p}><rect x="3" y="7" width="10" height="7" rx="1.4" /><path d="M5.2 7V5a2.8 2.8 0 0 1 5.6 0v2" /></Svg>;
export const IconUnlock = (p: P) => <Svg {...p}><rect x="3" y="7" width="10" height="7" rx="1.4" /><path d="M5.2 7V5a2.8 2.8 0 0 1 5.4-1" /></Svg>;

/** State glyphs: shape carries meaning so state never depends on color alone. */
export function StateGlyph({ state, size = 10 }: { state: string; size?: number }) {
  const s = size;
  if (state === "KILLED" || state === "OFF" || state === "ACTIVE" || state === "FAILED")
    return <svg width={s} height={s} viewBox="0 0 10 10" aria-hidden="true"><rect x="1" y="1" width="8" height="8" rx="1.5" fill="currentColor" /></svg>;
  if (state === "DEGRADED" || state === "RESTRICTED" || state === "PARTIAL" || state === "RESTORE_FAILED")
    return <svg width={s} height={s} viewBox="0 0 10 10" aria-hidden="true"><path d="M5 .8 9.4 9H.6Z" fill="currentColor" /></svg>;
  return <svg width={s} height={s} viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="currentColor" /></svg>;
}
