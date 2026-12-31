export const state = ({stage}) => ({
  "start": "Begin write transaction",
  "no": "Reload decision",
  "yes": "Compare versions",
  "work": "Prepare saved revision",
  "check": "Insert decision",
  "done": "Return new version",
  "failed": "Check unsuccessful"
})[stage];
export const group = ({stage}) => stage === "done" ? "Complete" :
  ["no","failed"].includes(stage) ? "Other path" : "In progress";
export const colors = {"In progress":"blue","Other path":"orange",Complete:"teal"};
export const step = (action, from, to) => ({
  ConcurrentSave: "Write aborted",
  Gate: to.currentVersion ? "currentVersion" : "otherwise",
  Work: "proceed", Check: "check result",
  Finish: to.checked ? "pass" : "fail", Stop: "end",
})[action];
