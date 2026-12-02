import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '../../api/client';
import { AuthProvider, mintDevToken, TOKEN_STORAGE_KEY } from '../../auth/AuthContext';
import type { Lead } from '../../api/types';
import type { Role } from '../../types/roles';
import LeadPipeline from '../LeadPipeline';

vi.mock('../../api/client', () => {
  class ApiError extends Error {
    constructor(status: number, detail: string) {
      super(`API ${status}: ${detail}`);
      this.name = 'ApiError';
    }
  }
  return { api: { listLeads: vi.fn(), transitionLeadStatus: vi.fn() }, ApiError };
});

function renderPipeline(role: Role) {
  localStorage.setItem(TOKEN_STORAGE_KEY, mintDevToken(role));
  return render(
    <AuthProvider>
      <LeadPipeline />
    </AuthProvider>,
  );
}

const LEADS: Lead[] = [
  {
    lead_id: 'lead-1',
    child_name: 'Maria Santos',
    parent_name: 'Ana Santos',
    contact_no: '09171234567',
    target_level: 'Grade 10',
    lead_status: 'New Inquiry',
    created_at: '2026-02-01T00:00:00Z',
  },
  {
    lead_id: 'lead-2',
    child_name: 'John Cruz',
    contact_no: '09187654321',
    lead_status: 'Enrolled',
    created_at: '2026-02-02T00:00:00Z',
  },
];

beforeEach(() => {
  localStorage.clear();
  vi.mocked(api.listLeads).mockReset().mockResolvedValue(LEADS);
  vi.mocked(api.transitionLeadStatus).mockReset();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe('LeadPipeline (P-6.4)', () => {
  it('renders lead rows grouped by status', async () => {
    renderPipeline('teacher');

    await screen.findByText('Maria Santos');
    expect(screen.getByText('John Cruz')).toBeInTheDocument();

    const newColumn = screen.getByRole('region', { name: 'New Inquiry leads' });
    expect(newColumn).toHaveTextContent('Maria Santos');
    expect(newColumn).not.toHaveTextContent('John Cruz');

    const enrolledColumn = screen.getByRole('region', { name: 'Enrolled leads' });
    expect(enrolledColumn).toHaveTextContent('John Cruz');
    expect(enrolledColumn).not.toHaveTextContent('Maria Santos');
  });

  it('Teacher sees read-only (no status-change action)', async () => {
    renderPipeline('teacher');

    await screen.findByText('Maria Santos');
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(
      screen.getByText('Read-only view — status changes require Principal or Admin.'),
    ).toBeInTheDocument();
  });

  it('Principal can change a lead status; the card moves and the API is called', async () => {
    vi.mocked(api.transitionLeadStatus).mockResolvedValue({
      ...LEADS[0],
      lead_status: 'School Tour',
    });
    renderPipeline('principal');

    const select = await screen.findByRole('combobox', {
      name: 'Change status for Maria Santos',
    });
    fireEvent.change(select, { target: { value: 'School Tour' } });

    await waitFor(() =>
      expect(api.transitionLeadStatus).toHaveBeenCalledWith('lead-1', {
        lead_status: 'School Tour',
      }),
    );

    const schoolTourColumn = screen.getByRole('region', { name: 'School Tour leads' });
    expect(schoolTourColumn).toHaveTextContent('Maria Santos');
    const newColumn = screen.getByRole('region', { name: 'New Inquiry leads' });
    expect(newColumn).not.toHaveTextContent('Maria Santos');
  });

  it('surfaces the API error when a status change is rejected', async () => {
    vi.mocked(api.transitionLeadStatus).mockRejectedValue(new ApiError(403, 'forbidden'));
    renderPipeline('principal');

    const select = await screen.findByRole('combobox', {
      name: 'Change status for Maria Santos',
    });
    fireEvent.change(select, { target: { value: 'Withdrawn' } });

    expect(await screen.findByRole('alert')).toHaveTextContent('API 403: forbidden');
  });
});
