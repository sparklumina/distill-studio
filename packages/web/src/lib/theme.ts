/**
 * Embed theming.
 *
 * Only the variables ratified for host overrides may be touched: the clay
 * accents, the sans font family and the medium radius. Status, ink, surface
 * and chart colours stay under our control so their meaning never drifts.
 */

export type EmbedTheme = 'light' | 'dark' | 'auto';

export const THEME_WHITELIST = [
  '--accent-clay',
  '--accent-clay-hover',
  '--accent-clay-strong',
  '--accent-clay-soft',
  '--font-sans',
  '--radius-md',
] as const;

export type ThemeVariable = (typeof THEME_WHITELIST)[number];

export type ThemeOverrides = Partial<Record<ThemeVariable, string>>;

/**
 * Friendly aliases hosts may use instead of raw custom-property names.
 * Anything not listed here (and not a whitelisted variable) is dropped.
 */
const ALIASES: Record<string, ThemeVariable> = {
  accent: '--accent-clay',
  accentHover: '--accent-clay-hover',
  accentStrong: '--accent-clay-strong',
  accentSoft: '--accent-clay-soft',
  font: '--font-sans',
  radius: '--radius-md',
};

export function resolveThemeKey(key: string): ThemeVariable | null {
  if (isThemeVariable(key)) return key;
  return ALIASES[key] ?? null;
}

export function isThemeVariable(name: string): name is ThemeVariable {
  return (THEME_WHITELIST as readonly string[]).includes(name);
}

/** Keep only whitelisted variables with a non-empty string value. */
export function sanitiseTheme(theme: Record<string, unknown> | null | undefined): ThemeOverrides {
  const result: ThemeOverrides = {};
  if (!theme || typeof theme !== 'object') return result;
  for (const [key, value] of Object.entries(theme)) {
    const name = resolveThemeKey(key);
    if (!name) continue;
    if (typeof value !== 'string' || value.trim() === '') continue;
    result[name] = value.trim();
  }
  return result;
}

/** Apply the sanitised theme as inline custom properties on the root element. */
export function applyTheme(root: HTMLElement, theme: Record<string, unknown> | null | undefined) {
  const overrides = sanitiseTheme(theme);
  for (const name of THEME_WHITELIST) {
    if (name in overrides) root.style.setProperty(name, overrides[name] as string);
    else root.style.removeProperty(name);
  }
  return overrides;
}

/**
 * Sanitised overrides as a React style object. The variables must sit on the
 * element that also declares the token block (`.distill-studio-root`);
 * inherited values from an outer wrapper would lose to that block.
 */
export function themeStyle(
  theme: Record<string, unknown> | null | undefined,
): Record<string, string> {
  const overrides = sanitiseTheme(theme);
  const style: Record<string, string> = {};
  for (const name of THEME_WHITELIST) {
    if (name in overrides) style[name] = overrides[name] as string;
  }
  return style;
}

/** The library only ships the light theme; `dark` and `auto` keep the tokens. */
export function resolveTheme(theme: EmbedTheme | undefined): 'light' {
  void theme;
  return 'light';
}
