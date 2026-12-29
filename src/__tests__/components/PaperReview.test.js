import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { apiRequest } from '../../config/api';
import PaperReview, { requestsPaperReview } from '../../components/PaperReview';

jest.mock('../../config/api', () => ({ apiRequest: jest.fn() }));

const question = { filename: 'April.pdf', paper_id: 8, number: 'Q2', question: 'Expand (x+3)².', index: 1, credit: null };
function report(q) {
  const graded = Number(q.credit !== null);
  const missed = Number(q.credit === 0);
  return {
    files: [{ filename: q.filename }], total: 1, graded, missed, estimates: Number(Boolean(q.estimate)),
    topics: [{ topic: 'Algebra', questions: [q], graded, missed, accuracy: graded ? 100 * q.credit : null,
      papers_missed: missed, recurring: [] }],
  };
}
function Practice() {
  return <p>Starting {useLocation().state.topic}</p>;
}
function Page({ item }) {
  const [review, setReview] = useState(report(item));
  return <MemoryRouter><Routes>
    <Route path="/" element={<PaperReview messageId={21} review={review} onUpdate={r => setReview(r.paper_review)} />} />
    <Route path="/weakness-practice" element={<Practice />} />
  </Routes></MemoryRouter>;
}
beforeEach(() => apiRequest.mockReset());

test('a long review can be filtered by note and question number without grading', () => {
  const review = report(question);
  review.total = 7;
  review.topics[0].questions = Array.from({ length: 7 }, (_, i) => ({
    ...question, number: `Q${i + 1}`, index: i, note: i < 3 ? 'Possible red cross' : 'Circled',
  }));
  render(<MemoryRouter><PaperReview review={review} /></MemoryRouter>);
  const search = screen.getByRole('searchbox');
  fireEvent.change(search, { target: { value: 'CROSS' } });
  expect(screen.getByRole('status')).toHaveTextContent('3 matches');
  expect(screen.queryByText(/Circled/)).not.toBeInTheDocument();
  fireEvent.change(search, { target: { value: 'Q7' } });
  expect(screen.getByRole('status')).toHaveTextContent('1 match');
  expect(screen.getByText('Review note · Circled')).toBeInTheDocument();
  expect(apiRequest).not.toHaveBeenCalled();
});

test('a visual review note stays ungraded until the learner decides', () => {
  render(<Page item={{ ...question, note: 'Circled on page 2' }} />);
  expect(screen.getByText('Review note · Circled on page 2')).toBeInTheDocument();
  expect(screen.getByText('1 topic · 0 of 1 graded')).toBeInTheDocument();
  expect(screen.queryByText('Accept all AI estimates')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Flag as missed' })).toBeEnabled();
  expect(apiRequest).not.toHaveBeenCalled();
});

test('explicit personal weakness requests select review and ordinary attachments stay in normal chat', () => {
  expect(requestsPaperReview('Find the topics I am weak at across my exam papers')).toBe(true);
  expect(requestsPaperReview('Flag every question I got wrong')).toBe(true);
  expect(requestsPaperReview('Find mistakes in my paper without saving or updating my profile')).toBe(false);
  expect(requestsPaperReview('Summarize these documents')).toBe(false);
});

test('ungraded work stays neutral until a student marks the exact question', async () => {
  apiRequest.mockResolvedValue({ paper_review: report({ ...question, credit: 0 }) });
  render(<Page item={question} />);
  expect(screen.queryByText('0%')).not.toBeInTheDocument();
  fireEvent.click(screen.getByText('Algebra'));
  fireEvent.click(screen.getByRole('button', { name: 'Flag as missed' }));
  expect(await screen.findByText('Flagged')).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledWith('/chat/paper-reviews/21/grade', {
    method: 'POST', body: JSON.stringify({ action: 'missed', paper_id: 8, index: 1 }),
  });
  expect(screen.getByText('Open Weak Areas')).toHaveAttribute('href', '/weaknesses');
  fireEvent.click(screen.getByRole('link', { name: 'Practice Algebra' }));
  expect(screen.getByText('Starting Algebra')).toBeInTheDocument();
});

test('bulk estimates require confirmation and do not change if the request fails', async () => {
  apiRequest.mockRejectedValue(new Error('Please retry'));
  render(<Page item={{ ...question, estimate: 'incorrect' }} />);
  fireEvent.click(screen.getByText('Accept all AI estimates'));
  expect(apiRequest).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Confirm and save'));
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Please retry'));
  expect(screen.getByText('AI estimates (1)')).toBeInTheDocument();
});
