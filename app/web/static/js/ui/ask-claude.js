/* Web 是只读看板:改动都在 Claude Code 会话里做。
 *
 * 想改什么时,把一句现成的话复制到剪贴板,用户粘贴进 Claude Code 就行。
 */
import { toast } from './toast.js';

/**
 * 复制一句给 Claude Code 的话并提示。剪贴板不可用(非安全上下文)时把原话放在提示里。
 *
 * @param {string} text 粘贴进 Claude Code 的那句话
 * @param {string} [title] 提示标题
 */
export async function askClaude(text, title = '在 Claude Code 里改') {
  let copied = false;
  try {
    await navigator.clipboard.writeText(text);
    copied = true;
  } catch {
    copied = false;
  }
  toast(copied ? `已复制:「${text}」,粘贴到 Claude Code 即可` : `在 Claude Code 里说:「${text}」`, {
    type: 'brand',
    title,
    duration: 8000,
  });
  return copied;
}
