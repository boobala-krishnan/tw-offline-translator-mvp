export interface DemoPhrase {
  transcriptZhTw: string;
  translationEn: string;
}

/**
 * Deterministic phrasebook for Demo mode. Mirrors backend/linguatw/services/demo.py
 * so the UI can demonstrate the flow with the backend switched off entirely.
 * These are hand-written canned examples, not model output.
 */
export const DEMO_PHRASES: readonly DemoPhrase[] = [
  { transcriptZhTw: '請問，捷運站怎麼走？', translationEn: 'Excuse me, how do I get to the MRT station?' },
  { transcriptZhTw: '我要一杯冰美式，謝謝。', translationEn: "I'd like an iced Americano, please." },
  { transcriptZhTw: '這個多少錢？', translationEn: 'How much is this?' },
  { transcriptZhTw: '可以幫我叫計程車嗎？', translationEn: 'Could you call a taxi for me?' },
  { transcriptZhTw: '不好意思，我聽不太懂。', translationEn: "Sorry, I don't quite understand." },
  {
    transcriptZhTw: '請問附近有好吃的牛肉麵嗎？',
    translationEn: 'Excuse me, is there a good beef noodle place nearby?',
  },
  { transcriptZhTw: '廁所在哪裡？', translationEn: 'Where is the restroom?' },
  { transcriptZhTw: '謝謝你的幫忙。', translationEn: 'Thank you for your help.' },
];

export const DEMO_NOTE =
  'Demo phrasebook only. Your microphone and the backend are not used, and no model is loaded.';

export function nextDemoPhrase(index: number): { phrase: DemoPhrase; resolvedIndex: number } {
  const count = DEMO_PHRASES.length;
  const resolvedIndex = ((index % count) + count) % count;
  const phrase = DEMO_PHRASES[resolvedIndex];
  if (!phrase) {
    throw new Error('Demo phrasebook is empty');
  }
  return { phrase, resolvedIndex };
}
