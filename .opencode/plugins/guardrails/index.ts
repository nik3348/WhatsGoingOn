import { Plugin } from "@opencode/plugin"
import { readFileSync } from "node:fs"

// Warns (never silently fails) when an edit leaves debug statements behind.
// Formatting is handled by "formatter": true in opencode.jsonc; this plugin
// only scans the touched file after edit/write/patch tool calls.
const TS_DEBUG = [/console\.log\s*\(/, /\bdebugger\s*;/]
const PY_DEBUG = [/^\s*breakpoint\s*\(/m, /^\s*(import\s+pdb|pdb\.set_trace\s*\()/m]

function pathFrom(input) {
  if (!input || typeof input !== "object") return null
  for (const key of ["filePath", "path", "file"]) {
    if (typeof input[key] === "string") return input[key]
  }
  return null
}

function scan(path, content) {
  const hits = []
  if (/\.(ts|tsx|js|jsx)$/.test(path)) {
    for (const pattern of TS_DEBUG) {
      if (pattern.test(content)) hits.push(pattern.source)
    }
  }
  if (/\.py$/.test(path)) {
    for (const pattern of PY_DEBUG) {
      if (pattern.test(content)) hits.push(pattern.source)
    }
  }
  return hits
}

export default Plugin.define({
  id: "whats-going-on.guardrails",
  async setup(ctx) {
    await ctx.tool.hook("execute.after", (event) => {
      if (event.status !== "completed") return
      if (!["edit", "write", "patch"].includes(event.tool)) return

      const path = pathFrom(event.input)
      if (!path) return

      let content
      try {
        content = readFileSync(path, "utf8")
      } catch {
        return
      }

      const hits = scan(path, content)
      if (hits.length === 0) return

      event.result = {
        ...event.result,
        metadata: {
          ...event.result?.metadata,
          guardrailWarning: `Debug statement(s) left in ${path}: ${hits.join(", ")}`,
        },
      }
    })
  },
})
