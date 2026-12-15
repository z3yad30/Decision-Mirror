// Maps the pages' hard-coded colours onto theme tokens, so light and dark work everywhere.
const hsl = (r, g, b) => {
  const [x, y, z] = [r, g, b].map((v) => v / 255);
  const max = Math.max(x, y, z), min = Math.min(x, y, z), l = (max + min) / 2, d = max - min;
  const s = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
  const h = !d ? 0 : max === x ? ((y - z) / d + 6) % 6 : max === y ? (z - x) / d + 2 : (x - y) / d + 4;
  return { h: h * 60, s, l };
};

function token(prop, { h, s, l }) {
  const status = s > 0.35 && (h < 45 || h > 340 || (h > 80 && h < 180));
  if (/^(border|outline)/.test(prop)) return !status && l > 0.7 ? "line" : null;
  if (/^(background|--tw-gradient)/.test(prop)) {
    if (status) return null;
    if (l > 0.95) return "surface";
    if (l > 0.82) return "tint";
    if (l < 0.25) return "panel";
    return s > 0.12 ? "brand" : null;
  }
  if (prop === "color" && !status) {
    if (l < 0.35) return "ink";
    if (l < 0.66) return "soft";
  }
  return null;
}

const COLOR = /#([0-9a-f]{6}|[0-9a-f]{3})\b|rgb\((\d+) (\d+) (\d+)(?: \/ ([^()]*(?:\([^()]*\))?))?\)/gi;

export default () => ({
  postcssPlugin: "dm-theme",
  Declaration(decl) {
    if (!/^(color|background|border|outline|--tw-gradient)/.test(decl.prop)) return;
    const next = decl.value.replace(COLOR, (match, hex, r, g, b, alpha) => {
      if (hex) {
        const full = hex.length === 3 ? [...hex].map((c) => c + c).join("") : hex;
        [r, g, b] = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16));
      }
      // Faint white overlays belong to the dark panels and stay as they are.
      if (parseFloat(alpha) < 0.5 && +r > 240 && +g > 240) return match;
      const name = token(decl.prop, hsl(+r, +g, +b));
      return name ? `rgb(var(--c-${name}) / ${alpha ?? 1})` : match;
    });
    if (next !== decl.value) decl.value = next;
  },
});
