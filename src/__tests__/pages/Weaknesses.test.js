import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Weaknesses from '../../pages/Weaknesses';
import { queuedAIJsonFetch } from '../../services/aiJobService';
import { getRecentMistakes } from '../../services/weaknessMistakeService';
import { getClassEvidence } from '../../services/institutionService';
import { apiRequest } from '../../config/api';
jest.mock('../../services/institutionService', () => ({getClassEvidence: jest.fn()}));
jest.mock('../../config/api', () => ({apiRequest: jest.fn()}));
jest.mock('../../config',()=>({API_URL:'http://localhost/api'}));
jest.mock('../../components/MathRenderer',()=>({content,className})=><span className={className}>{content}</span>);
jest.mock('../../services/aiJobService',()=>({queuedAIJsonFetch:jest.fn()}));
jest.mock('../../services/weaknessMistakeService',()=>({getRecentMistakes:jest.fn(),explainMistake:jest.fn()}));
jest.mock('../../components/WeaknessTracker/WeaknessTracker',()=>()=>null);
jest.mock('../../components/RLInsights/RLInsights',()=>()=>null);
jest.mock('../../components/SocialHubChrome',()=>({children, sidebarLead})=><div>{sidebarLead}{children}</div>);
beforeEach(() => {
  apiRequest.mockResolvedValue([]);
  getClassEvidence.mockResolvedValue(null);
});

test('class review items suppress the empty state until a refresh confirms the retry', async () => {
  localStorage.setItem('token', 'test');
  localStorage.setItem('username', 'learner');
  queuedAIJsonFetch.mockResolvedValue({ok:true, json:async () => ({weak_areas:{}})});
  getRecentMistakes.mockResolvedValue({mistakes:[], topics:[]});
  getClassEvidence.mockResolvedValueOnce({weak:[{
    chapter:'Counting outcomes', title:'Probability quiz', subject:'Evening cohort',
    missed:1, total:5, url:'/student/learning?section=1&view=Checkpoints&item=2',
  }]}).mockResolvedValueOnce({weak:[]});
  render(<MemoryRouter><Weaknesses /></MemoryRouter>);
  const review = await screen.findByRole('link', {name:/Counting outcomes.*Review and retry/});
  expect(review).toHaveAttribute('href', '/student/learning?section=1&view=Checkpoints&item=2');
  expect(screen.getByRole('button', {name:'Practice now'})).toBeEnabled();
  expect(screen.queryByText('No weak topics detected.')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', {name:'Refresh Priority diagnosis'}));
  await screen.findByText('No weak topics detected.');
  expect(screen.queryByText('Counting outcomes')).not.toBeInTheDocument();
});
test('diagnosis uses current weaknesses rather than historical mistake topics, and refreshes both',async()=>{
 localStorage.setItem('token','test'); localStorage.setItem('username','learner');
 queuedAIJsonFetch.mockResolvedValue({ok:true,json:async()=>({weak_areas:{critical:[{topic:'Fractions',accuracy:20,total_attempts:5}]}})});
 getRecentMistakes.mockResolvedValue({mistakes:[],topics:[{topic:'none',accuracy:0},{topic:'Mastered topic',accuracy:95}]});
 render(<MemoryRouter><Weaknesses/></MemoryRouter>);
 await screen.findByText('Fractions');
 expect(screen.queryByText('Unclassified concept')).not.toBeInTheDocument();
 expect(screen.queryByText('Mastered topic')).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Refresh Priority diagnosis'}));
 await waitFor(()=>expect(queuedAIJsonFetch).toHaveBeenCalledTimes(2));
 expect(getRecentMistakes).toHaveBeenCalledTimes(2);
});
