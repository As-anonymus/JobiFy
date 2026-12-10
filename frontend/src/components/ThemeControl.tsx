import { setTheme, useThemePref, type ThemePref } from "../theme";
import { Segmented } from "./Segmented";

const OPTIONS: { value: ThemePref; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
  { value: "system", label: "System" },
];

/** Dark / Light / System. Switches live and persists in localStorage. */
export function ThemeControl() {
  return <Segmented label="Theme" options={OPTIONS} value={useThemePref()} onChange={setTheme} />;
}
