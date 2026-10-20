import { EnumTag } from '../../shared/presentation/EnumTag';

export function ProjectGroupLink({ state, chatId }: { state?: string | null; chatId?: string }) {
  if (state === 'SUCCEEDED' && chatId && /^oc_[A-Za-z0-9_-]+$/.test(chatId)) {
    return <a href={`https://applink.feishu.cn/client/chat/open?openChatId=${encodeURIComponent(chatId)}`} target="_blank" rel="noopener noreferrer">打开项目群</a>;
  }
  return state ? <EnumTag domain="projectGroup" value={state} /> : <span>—</span>;
}
