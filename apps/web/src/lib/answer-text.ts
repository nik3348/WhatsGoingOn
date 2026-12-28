export interface Span {
  text: string
  bold: boolean
}

export type Block =
  | { type: 'paragraph'; spans: Array<Span> }
  | { type: 'list'; items: Array<Array<Span>> }

/** Parse the only formatting the prompt allows: "- " bullets and **bold**. */
export function parseAnswer(answer: string): Array<Block> {
  const blocks: Array<Block> = []
  for (const line of answer.split('\n')) {
    const text = line.trim()
    if (text === '') continue
    const bullet = /^[-*]\s+(.*)$/.exec(text)
    const last = blocks.at(-1)
    if (!bullet) {
      blocks.push({ type: 'paragraph', spans: parseSpans(text) })
    } else if (last?.type === 'list') {
      last.items.push(parseSpans(bullet[1]))
    } else {
      blocks.push({ type: 'list', items: [parseSpans(bullet[1])] })
    }
  }
  return blocks
}

function parseSpans(text: string): Array<Span> {
  // A capturing split puts the bold parts at the odd positions.
  return text
    .split(/\*\*(.+?)\*\*/)
    .map((part, index) => ({ text: part, bold: index % 2 === 1 }))
    .filter((span) => span.text !== '')
}
