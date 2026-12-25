export default function QuestionEditor({ question, index, update, remove }) {
  return <fieldset className="b2b-question b2b-pilot-question">
    <legend>Question {index + 1}</legend>
    <label>Question text<textarea required minLength={5} maxLength={2000} rows={2} value={question.prompt} onChange={e => update('prompt', e.target.value)} /></label>
    <div className="b2b-inline-fields">
      {question.options.map((option, i) => <label key={i}>Option {String.fromCharCode(65 + i)}
        <input required maxLength={1000} value={option} onChange={e => update('options', question.options.map((text, j) => i === j ? e.target.value : text))} />
      </label>)}
    </div>
    <label>Correct option<select value={question.correct_index} onChange={e => update('correct_index', Number(e.target.value))}>
      {question.options.map((option, i) => <option key={i} value={i}>{String.fromCharCode(65 + i)}{option && ` · ${option}`}</option>)}
    </select></label>
    <label>Explanation<textarea required minLength={10} maxLength={3000} rows={2} value={question.explanation} onChange={e => update('explanation', e.target.value)} /></label>
    <label>Page or section in the resource<input required minLength={3} maxLength={1000} placeholder="For example, page 2, worked example" value={question.source} onChange={e => update('source', e.target.value)} /></label>
    {remove && <button type="button" className="ci-action" onClick={remove}>Remove question {index + 1}</button>}
  </fieldset>;
}
