// npm runs this in desktop-appliance-loop on Windows and Linux.
const { existsSync } = require('node:fs');
const { spawnSync } = require('node:child_process');
const local = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python';
const result = spawnSync(existsSync(local) ? local : 'python', process.argv.slice(2), {
  stdio: 'inherit',
  env: { ...process.env, PYTHONUTF8: '1' },
});
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
