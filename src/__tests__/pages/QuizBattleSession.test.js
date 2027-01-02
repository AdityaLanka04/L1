import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';

const mockNavigate = jest.fn();

jest.mock('react-router-dom', () => ({
  ...jest.requireActual('react-router-dom'),
  useNavigate: () => mockNavigate,
  useParams: () => ({ battleId: '42' }),
}));

jest.mock('../../hooks/useSharedWebSocket', () => () => ({ isConnected: true }));
jest.mock('../../services/gamificationService', () => ({ trackBattleResult: jest.fn() }));
jest.mock('../../services/aiJobService', () => ({ queuedAIJsonFetch: jest.fn() }));
jest.mock('../../components/SocialHubChrome', () => ({ children }) => <div>{children}</div>);
jest.mock('../../components/MathRenderer', () => ({ content, className }) => (
  <div className={className}>{content}</div>
));

import QuizBattleSession from '../../pages/QuizBattleSession';

const longQuestion = 'In a federal constitutional system, which remedy most directly addresses an executive action that exceeds the authority delegated by the legislature while preserving the valid remainder of the statutory scheme?';
const longOption = 'A narrowly tailored declaration of invalidity combined with severance of the unauthorized executive provision';

const detailResponse = (mode) => ({
  battle: {
    id: 42,
    subject: 'Comparative constitutional law',
    difficulty: 'advanced',
    status: 'active',
    question_count: 5,
    time_limit_seconds: mode === 'blitz' ? 75 : 300,
    game_mode: mode,
    opponent: { username: 'opponent' },
  },
  questions: [{
    id: 7,
    question: longQuestion,
    // Active battles never include the answer key or explanation.
    options: [longOption, 'Mandamus in every case', 'Automatic constitutional amendment', 'No judicial remedy is available'],
  }],
});

const checkedAnswer = (selected) => ({
  status: 'success',
  question_id: 7,
  question_index: 0,
  selected_answer: selected,
  is_correct: selected === 0,
  correct_answer: 0,
  explanation: 'Severance preserves the valid statutory remainder.',
});

const mockApi = (detail) => {
  global.fetch = jest.fn(async (url, options = {}) => {
    if (url.includes('/submit_battle_answer')) {
      const body = JSON.parse(options.body);
      return { ok: true, status: 200, json: async () => checkedAnswer(body.selected_answer) };
    }
    if (url.includes('/complete_quiz_battle')) {
      return { ok: true, status: 200, json: async () => ({ status: 'success', both_completed: false }) };
    }
    return { ok: true, status: 200, json: async () => detail };
  });
};

const renderMode = async (mode, detail = detailResponse(mode)) => {
  mockApi(detail);
  render(<MemoryRouter><QuizBattleSession /></MemoryRouter>);
  await screen.findByText(longQuestion);
};

describe.each([
  ['classic', 'Classic'],
  ['speed', 'Speed Battle'],
  ['blitz', 'Blitz'],
  ['sudden_death', 'Sudden Death'],
])('QuizBattleSession %s mode', (mode, label) => {
  afterEach(() => {
    jest.restoreAllMocks();
    jest.clearAllTimers();
  });

  it('renders the mode and every complete answer without truncating the DOM content', async () => {
    await renderMode(mode);

    expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    expect(screen.getByText(longOption)).toBeInTheDocument();
    expect(screen.getAllByRole('button').filter((button) => button.classList.contains('answer-option'))).toHaveLength(4);
    if (mode === 'blitz') expect(screen.getByText('15s')).toBeInTheDocument();
  });
});

it('submits Sudden Death immediately after the first incorrect answer', async () => {
  jest.useFakeTimers();
  await renderMode('sudden_death');

  fireEvent.click(screen.getByRole('button', { name: /Mandamus in every case/i }));
  await waitFor(() => expect(screen.getByRole('button', { name: /Mandamus in every case/i })).toHaveClass('incorrect'));
  await act(async () => { jest.advanceTimersByTime(1200); });

  await waitFor(() => expect(global.fetch).toHaveBeenCalledWith(
    expect.stringContaining('/complete_quiz_battle'),
    expect.objectContaining({ method: 'POST' }),
  ));
  const submitCall = global.fetch.mock.calls.find(([url]) => url.includes('/complete_quiz_battle'));
  const payload = JSON.parse(submitCall[1].body);
  expect(payload.answers).toHaveLength(1);
  expect(payload.answers[0].is_correct).toBe(false);
  expect(payload).not.toHaveProperty('score');
  jest.useRealTimers();
});

it('asks the server to check an answer and highlights the key it returns', async () => {
  await renderMode('classic');

  fireEvent.click(screen.getByRole('button', { name: /Mandamus in every case/i }));

  const checkCall = await waitFor(() => {
    const call = global.fetch.mock.calls.find(([url]) => url.includes('/submit_battle_answer'));
    expect(call).toBeDefined();
    return call;
  });
  expect(JSON.parse(checkCall[1].body)).toEqual({ battle_id: 42, question_id: 7, selected_answer: 1 });
  await waitFor(() => expect(screen.getByRole('button', { name: new RegExp(longOption, 'i') })).toHaveClass('correct'));
  expect(screen.getByRole('button', { name: /Mandamus in every case/i })).toHaveClass('incorrect');
});

it('resumes after answers the server already recorded and uses its clock', async () => {
  const detail = detailResponse('classic');
  detail.questions.push({ id: 8, question: 'Second question?', options: ['One', 'Two', 'Three', 'Four'] });
  detail.battle.time_remaining_seconds = 125;
  detail.battle.your_progress = [checkedAnswer(0)];
  mockApi(detail);

  render(<MemoryRouter><QuizBattleSession /></MemoryRouter>);

  expect(await screen.findByText('Second question?')).toBeInTheDocument();
  expect(screen.getByText('2:05')).toBeInTheDocument();
});

it('opens a completed battle in results instead of replaying its questions', async () => {
  const completed = detailResponse('classic');
  completed.battle = {
    ...completed.battle,
    status: 'completed',
    your_completed: true,
    opponent_completed: true,
    your_score: 1,
    opponent_score: 0,
    your_result: 'win',
    your_answers: [{ selected_answer: 0, is_correct: true }],
    opponent_answers: [{ selected_answer: 1, is_correct: false }],
  };
  global.fetch = jest.fn().mockResolvedValue({ ok: true, json: async () => completed });

  render(<MemoryRouter><QuizBattleSession /></MemoryRouter>);

  expect(await screen.findByRole('heading', { name: 'Victory!' })).toBeInTheDocument();
  expect(screen.getByText('Question by Question Breakdown')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: new RegExp(longOption, 'i') })).not.toBeInTheDocument();
  expect(global.fetch).toHaveBeenCalledTimes(1);
});
