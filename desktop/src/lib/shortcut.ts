// Shortcuts as the global-shortcut plugin reads them ("Alt+Space", "Super+Shift+K") and as
// people read them (⌥Space on a Mac, Alt+Space elsewhere).

import { m } from "$frontend/paraglide/messages";

const MAC = /Mac/.test(navigator.userAgent);

const MODIFIERS: [test: (event: KeyboardEvent) => boolean, name: string][] = [
  [(event) => event.ctrlKey, "Control"],
  [(event) => event.altKey, "Alt"],
  [(event) => event.shiftKey, "Shift"],
  [(event) => event.metaKey, "Super"],
];

/** The shortcut a key press makes, or null while only modifiers are held or none is. */
export function fromEvent(event: KeyboardEvent): string | null {
  const code = event.code;
  if (!code || /^(Alt|Control|Shift|Meta|OS)/.test(code)) return null;
  const modifiers = MODIFIERS.filter(([held]) => held(event)).map(([, name]) => name);
  // Without a modifier only function keys, so typing stays possible everywhere.
  if (!modifiers.length && !/^F\d+$/.test(code)) return null;
  const key = code.replace(/^Key/, "").replace(/^Digit/, "");
  return [...modifiers, key].join("+");
}

const MAC_SYMBOLS: Record<string, string> = {
  Control: "⌃", Alt: "⌥", Shift: "⇧", Super: "⌘", CommandOrControl: "⌘", CmdOrCtrl: "⌘", Command: "⌘", Cmd: "⌘",
};
const NAMES: Record<string, string> = {
  Control: "Ctrl", CommandOrControl: "Ctrl", CmdOrCtrl: "Ctrl", Super: "Win",
};

/** The shortcut's keys as this system names them, e.g. ["⌥", "Space"] or ["Alt", "Space"]. */
export function keys(shortcut: string): string[] {
  return shortcut.split("+").map((part) => {
    if (part === "Space") return m.desktop_key_space();
    return MAC ? (MAC_SYMBOLS[part] ?? part) : (NAMES[part] ?? part);
  });
}

/** How the shortcut reads on this system, e.g. "⌥Space" or "Alt+Space". */
export function display(shortcut: string): string {
  return keys(shortcut).join(MAC ? "" : "+");
}
