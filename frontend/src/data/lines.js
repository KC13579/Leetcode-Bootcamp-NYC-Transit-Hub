// Official line colors, shared by every badge, map and itinerary.
const LINE_COLORS = {
  "1": "#EE352E",
  "2": "#EE352E",
  "3": "#EE352E",
  "4": "#00933C",
  "5": "#00933C",
  "6": "#00933C",
  "7": "#B933AD",
  A: "#0039A6",
  C: "#0039A6",
  E: "#0039A6",
  B: "#FF6319",
  D: "#FF6319",
  F: "#FF6319",
  M: "#FF6319",
  G: "#6CBE45",
  J: "#996633",
  Z: "#996633",
  L: "#A7A9AC",
  N: "#FCCC0A",
  Q: "#FCCC0A",
  R: "#FCCC0A",
  W: "#FCCC0A",
  S: "#808183",
  SIR: "#0039A6",
};

const DARK_TEXT_LINES = new Set(["N", "Q", "R", "W"]);

export function lineColor(line) {
  return LINE_COLORS[line] || "#5F6368";
}

export function lineUsesDarkText(line) {
  return DARK_TEXT_LINES.has(line);
}
