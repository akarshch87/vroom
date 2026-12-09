import { useEffect, useState } from 'react';
import { call, type EngineerAi, type Run } from './model';
import { Evidence, type Report } from './RaceEngineer';
import './engineer.css';

type Turn = { question: string; result?: Report; error?: string };
// Conversations live outside the component, so switching between All runs and One run (or a refresh of the
// drive list) doesn't wipe them, and an answer that arrives after you switched away is still there when you come back.
const chats = new Map<string, Turn[]>();
const asking = new Set<string>();
const suggestions = ['Where did I lose time?', 'What should I fix first?', 'How have I improved?', 'What is my theoretical best?'];

/** The race engineer conversation, sized to sit beside the replay. */
export function EngineerChat({ run, reference, scope, debrief, seek, turnAt, view = 'one' }: {
  run: Run; reference?: Run; scope: string; debrief?: Report; seek: (time: number) => void;
  /** Which screen vroomie is answering about: All runs (every run on the course) or One run (this run vs its ghost). */
  view?: 'all' | 'one';
  /** Replay time of a turn, so every turn an answer names can be clicked. */
  turnAt?: (corner: number) => number | undefined;
}) {
  const key = `${run.key}|${reference?.key}|${scope}|${view}`;
  const [question, setQuestion] = useState('');
  const [, redraw] = useState(0);
  const pending = asking.has(key);
  const save = (at: string, turns?: Turn[]) => { if (turns) chats.set(at, turns); else chats.delete(at); redraw(value => value + 1); };
  const [assistant, setAssistant] = useState<EngineerAi>();
  useEffect(() => {
    let active = true;
    void call<EngineerAi>('engineerAi').then(value => { if (active) setAssistant(value); }).catch(() => {});
    return () => { active = false; };
  }, []);
  const turns = chats.get(key) ?? [];
  async function ask(text: string) {
    text = text.trim();
    if (!text || pending) return;
    // Earlier answers give the model context for follow-ups like "and the next corner?"
    const history = turns.flatMap(turn => turn.result ? [{ role: 'user', text: turn.question }, { role: 'assistant', text: turn.result.text }] : []);
    const asked = key;
    asking.add(asked);
    save(asked, [...turns, { question: text }]);
    setQuestion('');
    let answered: Turn;
    try { answered = { question: text, result: await call<Report>('raceEngineerAsk', run.key, reference?.key ?? null, scope, text, history, view) }; }
    catch (error) { answered = { question: text, error: String((error as Error)?.message ?? error) }; }
    asking.delete(asked);
    // Unless "New chat" was pressed while waiting, put the answer in its own conversation.
    if (chats.has(asked)) save(asked, [...turns, answered]); else redraw(value => value + 1);
  }
  return <section className="engineer eng-chat" aria-label="vroomie">
    <header className="eng-chat-head"><h2 className="vroomie-name">vroomie</h2>
      <span className="eng-ai-status" role="status"><span className={assistant?.active ? 'on' : ''} />
        {assistant ? assistant.active ? `${assistant.provider === 'ollama' ? 'Local AI' : 'Cloud AI'} · ${assistant.model}`
          : 'Built-in answers' : 'Checking…'}</span></header>
    <div className="eng-thread" aria-live="polite">
      {!turns.length && (debrief ? <div className="eng-turn"><Evidence report={debrief} seek={seek} turnAt={turnAt} /></div>
        : <p className="eng-muted">Reading your telemetry…</p>)}
      {turns.map((turn, i) => <div className="eng-turn" key={i}><p className="eng-asked">{turn.question}</p>
        {turn.result ? <><Evidence report={turn.result} seek={seek} turnAt={turnAt} /><small className="eng-muted">{turn.result.provider}
          </small></>
          : turn.error ? <p role="alert" className="loss">{turn.error}</p> : <p className="eng-muted eng-thinking">Reading your telemetry…</p>}</div>)}
    </div>
    {!turns.length && <div className="eng-suggestions">
      {suggestions.map(text => <button key={text} disabled={pending} onClick={() => void ask(text)}>{text}</button>)}</div>}
    <form onSubmit={event => { event.preventDefault(); void ask(question); }}><input value={question} maxLength={500}
      placeholder={turns.length ? 'Ask a follow-up' : 'Ask vroomie about this race'} aria-label="Question for vroomie"
      onChange={event => setQuestion(event.target.value)} />
      <button disabled={pending || !question.trim()} className="eng-action">{pending ? 'Thinking…' : 'Ask'}</button></form>
    {turns.length > 0 && <button type="button" disabled={pending} className="eng-action eng-new-chat" onClick={() => save(key)}>New chat</button>}
  </section>;
}
