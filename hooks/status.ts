import type { EngineInterface as Engine, Register } from 'claude-code'

// The guard's one switch is ~/.sessioncost/guard/config.json "on" (SESSIONCOST_GUARD_DIR moves the folder).
// This module only shows it; switching stays with /liveguard and `sessioncost guard on|off`. In the terminal it is
// a label beside the model; elsewhere (VS Code, the desktop app), which draw no footer labels for plugins, it is a
// short status line under the message box.
// The folder is taken only as a full path outside this project, as the guard's own hooks do: a repository cannot name one.
const WHERE = 'import os; h = os.path.join(os.path.expanduser("~"), ".sessioncost", "guard"); d = os.environ.get("SESSIONCOST_GUARD_DIR") or h; '
  + 'r = lambda p: os.path.normcase(os.path.realpath(p)); w = r(os.getcwd()); '
  + 'print(d if os.path.isabs(d) and not (r(d) + os.sep).startswith(w.rstrip(os.sep) + os.sep) else h)'

let config: string | undefined         // the config file's path, looked for once per load
let looked = false
let stop: (() => void) | undefined
let label: string | undefined          // what to show: undefined while the guard is off
let footer = false                     // this surface draws the footer's mode labels

async function where($: Engine): Promise<string | undefined> {
  try {
    if (!(await $.env.get('SESSIONCOST_GUARD_DIR'))) {       // nearly always: your home folder, and no program is started
      const home = (await $.env.get('USERPROFILE')) || (await $.env.get('HOME'))
      if (home) return `${home}/.sessioncost/guard/config.json`
    }
  } catch {
    // a Claude Code that cannot say: ask Python
  }
  // -I: Python loads nothing from the open project (a pathlib.py there would run); -S: no add-ons
  for (const py of ['python', 'py', 'python3']) {
    try {
      const dir = (await $.process.run([py, '-I', '-S', '-c', WHERE], { timeoutMs: 20000 })).stdout.trim()
      if (dir) return `${dir}/config.json`
    } catch {
      // not on the PATH: the next name
    }
  }
  return undefined
}

async function show($: Engine): Promise<void> {
  let next: string | undefined
  try {
    if (!looked) {
      looked = true
      config = await where($)
    }
    const c = config ? JSON.parse(await $.fs.read(config)) : { on: false }      // folder not known: say nothing
    // since 1.1 the guard is on unless you turned it off ("on": false), as guard_store.guard_on reads it
    next = c.on !== false ? (c.strict ? '🛡 Guard on (strict)' : '🛡 Guard on') : undefined
  } catch {
    next = '🛡 Guard on'               // no config yet: the guard is on by default
  }
  if (next !== label) {
    label = next
    $.ui.invalidate('ui.render')       // the footer label, where it is drawn
  }
  $.ui.status(footer ? undefined : label)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await show($)
    stop?.()
    stop = $.clock.every(5000, () => void show($))       // switched in a terminal: shown within 5 s
    return started
  })

  // /liveguard on or off: shown as soon as the guard's own prompt hook has switched it
  on('prompt.submit', async ($, e, next) => {
    const sent = await next(e)
    await show($)
    return sent
  }).catch(($, e, next) => next(e))     // a failure here never holds up your message

  // terminal: a label beside the model name (red shield, yellow words, so it is seen), and no status line. The desktop
  // app raises this too but draws nothing for it, so there the status line stays.
  on('ui.render', { component: 'SessionMode' }, async ($, e, next) => {
    if (e.surface !== 'terminal') return next(e)
    if (!footer) {
      footer = true
      $.ui.status(undefined)
    }
    if (!label) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    const rest = e.props.modes.length ? await next(e) : null      // the engine's own labels first, as it draws them
    return h(Box, { flexDirection: 'row' }, rest, rest ? h(Text, { dimColor: true }, ' & ') : null,
      h(Text, { color: 'error', bold: true }, '🛡 '), h(Text, { color: 'warning', bold: true }, label.replace('🛡 ', '')))
  })
}
