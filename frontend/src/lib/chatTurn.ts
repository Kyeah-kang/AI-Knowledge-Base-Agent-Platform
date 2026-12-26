import type { ChatMessage, SessionDetail } from "../api/chat";

/** 详情可能早于本轮提交，或只含长会话的前几百条。只为能核对的本轮消息补上真实 ID。 */
export function reconcileChatTurn(
  local: ChatMessage[],
  detail: Pick<SessionDetail, "messages" | "message_total">,
): ChatMessage[] {
  const saved = detail.messages;
  if (detail.message_total !== undefined && detail.message_total > saved.length) return local;

  const question = local.at(-2);
  const answer = local.at(-1);
  const savedQuestion = saved.at(-2);
  const savedAnswer = saved.at(-1);
  if (
    question?.role !== "user" || answer?.role !== "assistant" ||
    savedQuestion?.role !== "user" || savedAnswer?.role !== "assistant" ||
    savedQuestion.session_id !== question.session_id || savedAnswer.session_id !== answer.session_id ||
    savedQuestion.content !== question.content || savedAnswer.content !== answer.content ||
    (question.id > 0 && question.id !== savedQuestion.id) ||
    local.some((item) => item.id === savedAnswer.id || (question.id < 0 && item.id === savedQuestion.id))
  ) return local;

  const citations = savedAnswer.citations ?? savedAnswer.extra_meta?.citations ?? answer.citations;
  return [...local.slice(0, -2), savedQuestion, { ...savedAnswer, citations }];
}
