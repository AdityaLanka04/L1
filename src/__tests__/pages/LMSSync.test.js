import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import SchoolLMSSettings, { ClassLMSSync } from '../../components/SchoolLMSSettings';
import { institution } from '../../services/institutionService';

jest.mock('../../services/institutionService', () => ({ institution: jest.fn() }));
beforeEach(() => institution.mockReset());

it('connects Canvas and never shows the token again', async () => {
  institution.mockImplementation((path, body, method) => Promise.resolve(method === 'PUT'
    ? { connected: true, base_url: 'https://northstar.instructure.com', account_name: 'Meera Rao', linked_classes: 0, updated_at: '2026-12-29T10:00:00' }
    : { connected: false }));
  const notice = jest.fn();
  render(<SchoolLMSSettings org="1" onNotice={notice} onError={jest.fn()} />);
  fireEvent.change(await screen.findByLabelText('Canvas address'), { target: { value: 'northstar.instructure.com' } });
  fireEvent.change(screen.getByLabelText('Access token'), { target: { value: '1234~secret-token' } });
  expect(screen.getByLabelText('Access token')).toHaveAttribute('type', 'password');
  fireEvent.click(screen.getByRole('button', { name: 'Connect Canvas' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/companies/1/lms', { base_url: 'northstar.instructure.com', token: '1234~secret-token' }, 'PUT'));
  expect(await screen.findByText('Connected')).toBeInTheDocument();
  expect(screen.getByText('Meera Rao')).toBeInTheDocument();
  expect(screen.getByLabelText('Access token')).toHaveValue('');
  expect(notice).toHaveBeenCalledWith(expect.stringMatching(/Canvas connected/));
});

it('lets a teacher link a course from its address and send grades', async () => {
  const linked = { school_connected: true, base_url: 'https://northstar.instructure.com', link: { course_id: '777', course_name: 'Physics 11', course_url: 'https://northstar.instructure.com/courses/777', last_synced_at: '2026-12-29T10:00:00', last_result: { assignments: 2, grades: 41, students_matched: 21, unmatched: ['new@northstar.edu'] } } };
  institution.mockImplementation((path, body, method) => Promise.resolve(method === 'PUT' || path.endsWith('/sync') ? linked : { school_connected: true, base_url: 'https://northstar.instructure.com', link: null }));
  render(<ClassLMSSync sectionId={4} />);
  fireEvent.change(await screen.findByLabelText('Canvas course link or number'), { target: { value: 'https://northstar.instructure.com/courses/777/grades' } });
  fireEvent.click(screen.getByRole('button', { name: 'Link course' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/educator/sections/4/lms', { course_id: '777' }, 'PUT'));
  expect(await screen.findByRole('link', { name: 'Physics 11' })).toHaveAttribute('href', 'https://northstar.instructure.com/courses/777');
  expect(screen.getByText(/41 grades across 2 assignments/)).toHaveTextContent('Not in the Canvas course: new@northstar.edu');
  fireEvent.click(screen.getByRole('button', { name: 'Send grades now' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/educator/sections/4/lms/sync', {}));
  expect(await screen.findByRole('status')).toHaveTextContent('Sent 41 grades to Canvas.');
});

it('tells the teacher to ask the owner when the school has no LMS', async () => {
  institution.mockResolvedValue({ school_connected: false, base_url: null, link: null });
  render(<ClassLMSSync sectionId={4} />);
  expect(await screen.findByText(/has not connected Canvas yet/)).toBeInTheDocument();
});
