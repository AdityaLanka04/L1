import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import ClassLibraryImport, { FigureEditor, QuestionFigure } from '../../components/ClassLibraryImport';
import { institution } from '../../services/institutionService';

jest.mock('../../services/institutionService', () => ({ institution: jest.fn() }));
jest.mock('../../components/GraphRenderer', () => ({ content }) => <pre data-testid="diagram">{content}</pre>);

const library = {
  question_sets: [{ id: 3, title: 'Electric circuits', questions: 7, choice: 5, written: 2 }],
  flashcard_sets: [], notes: [{ id: 9, title: 'Ohm’s law' }], documents: [],
};
const drafts = {
  checkpoint: { title: 'Electric circuits', concept: 'Current', questions: [
    { prompt: 'What current flows?', options: ['2 A', '3 A'], correct_index: 1, explanation: 'I = V / R.', source: 'QB', figure: { kind: 'diagram', content: 'graph LR\n A-->B', alt: '' } },
    { prompt: 'Series current is equal everywhere.', options: ['True', 'False'], correct_index: 0, explanation: 'Correct.', source: 'QB' }] },
  assignment: { title: 'Electric circuits · written answers', description: 'Answer each question.\n\n1. Explain dimming.\n\n2. Compare wiring.', rubric_text: 'Model answers', points_possible: 3, status: 'draft' },
  skipped: [{ prompt: 'Which meter in the figure below…', reason: 'It refers to a figure that was not saved with the question.' }],
};

function mount() {
  const props = { section: '1', onCheckpoint: jest.fn(), onLesson: jest.fn(), onNotice: jest.fn(), onError: jest.fn() };
  institution.mockImplementation((path) => Promise.resolve(path === '/educator/library' ? library : path.endsWith('/library-import') ? drafts : { id: 44 }));
  render(<ClassLibraryImport {...props} />);
  fireEvent.click(screen.getByText(/Import from my library/));
  return props;
}

beforeEach(() => institution.mockReset());

it('turns a Question Bank set into a reviewed checkpoint and a draft written assignment', async () => {
  const props = mount();
  fireEvent.change(await screen.findByLabelText('Question Bank set'), { target: { value: '3' } });
  fireEvent.click(screen.getByRole('button', { name: 'Prepare drafts' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/educator/sections/1/library-import', { source_type: 'question_set', source_id: '3' }));
  expect(await screen.findByText('Checkpoint · 2 questions')).toBeInTheDocument();
  expect(screen.getByText('1 with diagrams or images kept')).toBeInTheDocument();
  expect(screen.getByText('Written assignment · 2 questions')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Not imported (1)'));
  expect(screen.getByText(/not saved with the question/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Review checkpoint' }));
  expect(props.onCheckpoint).toHaveBeenCalledWith(drafts.checkpoint);
  fireEvent.click(screen.getByRole('button', { name: 'Save as draft assignment' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/educator/assignments', { ...drafts.assignment, section_id: 1 }));
  expect(props.onNotice).toHaveBeenCalledWith(expect.stringMatching(/saved as a draft assignment/));
});

it('lists every library type with counts', async () => {
  mount();
  const type = await screen.findByLabelText('Type');
  expect(type).toHaveTextContent('Question Bank set (1)');
  expect(type).toHaveTextContent('Note (1)');
  fireEvent.change(type, { target: { value: 'flashcard_set' } });
  expect(screen.getByLabelText('Flashcard set')).toHaveTextContent('Nothing saved yet');
  expect(screen.getByRole('button', { name: 'Prepare drafts' })).toBeDisabled();
});

it('renders diagrams and images, and edits figures', () => {
  const { rerender } = render(<QuestionFigure figure={{ kind: 'image', content: 'https://cdn.example/ohm.png', alt: 'Ohm symbol' }} />);
  expect(screen.getByRole('img', { name: 'Ohm symbol' })).toHaveAttribute('src', 'https://cdn.example/ohm.png');
  rerender(<QuestionFigure figure={null} />);
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
  const onChange = jest.fn();
  render(<FigureEditor index={0} figure={null} onChange={onChange} />);
  fireEvent.change(screen.getByLabelText('Figure for question 1'), { target: { value: 'diagram' } });
  expect(onChange).toHaveBeenCalledWith({ kind: 'diagram', content: '', alt: '' });
});

it('adds a learning path as ordered draft lessons', async () => {
  const onSaved = jest.fn(), onNotice = jest.fn();
  const lessons = [{ title: 'Forces', objective: 'o', content: 'c'.repeat(30), position: 1, minutes: 5, status: 'draft' }, { title: 'Newton’s second law', objective: 'o', content: 'c'.repeat(30), position: 2, minutes: 5, status: 'draft' }];
  institution.mockImplementation((path) => Promise.resolve(path === '/educator/library' ? { ...library, learning_paths: [{ id: 'p1', title: 'Mechanics', steps: 2 }] } : path.endsWith('/library-import') ? { lessons, sequence_title: 'Mechanics', skipped: [] } : { id: 1 }));
  render(<ClassLibraryImport section="1" onCheckpoint={jest.fn()} onLesson={jest.fn()} onNotice={onNotice} onError={jest.fn()} onSaved={onSaved} />);
  fireEvent.click(screen.getByText(/Import from my library/));
  fireEvent.change(await screen.findByLabelText('Type'), { target: { value: 'learning_path' } });
  fireEvent.change(screen.getByLabelText('Learning path'), { target: { value: 'p1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Prepare drafts' }));
  expect(await screen.findByText('Mechanics · 2 lessons in order')).toBeInTheDocument();
  expect(screen.getByText('Forces → Newton’s second law')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Add as draft lessons' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalled());
  expect(institution).toHaveBeenCalledWith('/educator/sections/1/lessons', lessons[0]);
  expect(institution).toHaveBeenCalledWith('/educator/sections/1/lessons', lessons[1]);
  expect(onNotice).toHaveBeenCalledWith('2 draft lessons added in order. Review each one, then publish.');
});

it('generates a quiz draft from a readable class material', async () => {
  const onCheckpoint = jest.fn();
  institution.mockImplementation((path) => Promise.resolve(
    path === '/educator/library' ? library
      : path === '/sections/1' ? { materials: [{ id: 5, title: 'Photosynthesis notes', contexthub: true }, { id: 6, title: 'Zip pack', contexthub: false }] }
        : path.endsWith('/generate') ? { checkpoint: { title: 'Photosynthesis check', concept: 'Photosynthesis', questions: [drafts.checkpoint.questions[1]] }, skipped: [] } : {}));
  render(<ClassLibraryImport section="1" onCheckpoint={onCheckpoint} onLesson={jest.fn()} onNotice={jest.fn()} onError={jest.fn()} />);
  fireEvent.click(screen.getByText(/Import from my library/));
  const select = await screen.findByLabelText('Class material');
  await waitFor(() => expect(select).toHaveTextContent('Photosynthesis notes'));
  expect(select).not.toHaveTextContent('Zip pack');
  fireEvent.change(select, { target: { value: '5' } });
  fireEvent.click(screen.getByRole('button', { name: 'Generate draft' }));
  await waitFor(() => expect(institution).toHaveBeenCalledWith('/educator/sections/1/generate', { material_id: 5, kind: 'quiz' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Review checkpoint' }));
  expect(onCheckpoint).toHaveBeenCalled();
});
