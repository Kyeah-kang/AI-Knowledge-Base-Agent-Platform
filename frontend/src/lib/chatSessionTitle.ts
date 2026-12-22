export function getChatSessionTitle(content: string): string {
  const normalized = content.trim().replace(/\s+/g, " ");
  const characters = Array.from(normalized);
  return characters.length > 40 ? `${characters.slice(0, 39).join("")}…` : normalized;
}
