import { useState } from "react";
import { logoColor } from "./JobCard";

// Each site's icon, bundled in public/sources (the phone never fetches it from the site). Company careers
// pages have no single site: they keep the letter badge.
const ICONS: Record<string, string> = {
  naukri: "naukri", workday: "workday", linkedin: "linkedin", linkedin_posts: "linkedin",
  greenhouse: "greenhouse", instahyre: "instahyre", indeed: "indeed",
};

export const sourceIcon = (portal: string): string | null => (ICONS[portal] ? `/sources/${ICONS[portal]}.png` : null);

/** The source's icon, or its first letter on a coloured badge when there is none (or it fails to load). */
export function SourceLogo({ portal, name }: { portal: string; name: string }) {
  const [broken, setBroken] = useState(false);
  const icon = broken ? null : sourceIcon(portal);
  if (icon) {
    return <img className="logo img" src={icon} alt="" aria-hidden="true" onError={() => setBroken(true)} />;
  }
  return <span className="logo" aria-hidden="true" style={{ background: logoColor(name) }}>{name.charAt(0)}</span>;
}
