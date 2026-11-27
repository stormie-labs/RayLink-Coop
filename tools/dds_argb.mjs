// Transport straight RGBA to the shared DDS encoder using Python on PATH.
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const encoder = fileURLToPath(new URL('./dds_argb.py', import.meta.url));

export function encodeDdsArgb(width, height, rgba, { clearTransparentRgb = false } = {}) {
  const args = ['-I', encoder, String(width), String(height)];
  if (clearTransparentRgb) args.push('--clear-transparent-rgb');
  const result = spawnSync('python', args, {
    input: rgba,
    maxBuffer: Math.max(1024 * 1024, rgba.length + 128),
  });
  if (result.error) throw new Error(`Cannot run the DDS encoder: ${result.error.message}`, { cause: result.error });
  if (result.status !== 0) {
    const detail = result.stderr.toString().trim() || (result.signal ?? `exit ${result.status}`);
    throw new Error(`DDS encoder failed: ${detail}`);
  }
  return result.stdout;
}
