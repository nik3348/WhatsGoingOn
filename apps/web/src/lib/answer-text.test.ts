import { describe, expect, it } from 'vitest'

import { parseAnswer } from './answer-text'

const plain = (text: string) => [{ text, bold: false }]

describe('parseAnswer', () => {
  it('splits paragraphs at line breaks', () => {
    expect(parseAnswer('One.\n\nTwo.\nThree.')).toEqual([
      { type: 'paragraph', spans: plain('One.') },
      { type: 'paragraph', spans: plain('Two.') },
      { type: 'paragraph', spans: plain('Three.') },
    ])
  })

  it('joins neighbouring bullets into one list', () => {
    expect(parseAnswer('So far:\n- Mara\n* Finn\n\nDone.')).toEqual([
      { type: 'paragraph', spans: plain('So far:') },
      { type: 'list', items: [plain('Mara'), plain('Finn')] },
      { type: 'paragraph', spans: plain('Done.') },
    ])
  })

  it('marks bold names', () => {
    expect(parseAnswer('**Tom** hid it, says **Mara**.')).toEqual([
      {
        type: 'paragraph',
        spans: [
          { text: 'Tom', bold: true },
          { text: ' hid it, says ', bold: false },
          { text: 'Mara', bold: true },
          { text: '.', bold: false },
        ],
      },
    ])
  })

  it.each(['A ** loose pair', '-5 degrees', '<b>tag</b>'])(
    'leaves %j as text',
    (text) => {
      expect(parseAnswer(text)).toEqual([
        { type: 'paragraph', spans: plain(text) },
      ])
    },
  )
})
