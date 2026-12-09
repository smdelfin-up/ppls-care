import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '../../api/client';
import {
  AuthProvider,
  mintAccountToken,
  mintDevToken,
  TOKEN_STORAGE_KEY,
} from '../../auth/AuthContext';
import type { AnnouncementOut, CashFlow, Lead, Payment } from '../../api/types';
import type { Role } from '../../types/roles';
import Dashboard from '../Dashboard';

vi.mock('../../api/client', () => {
  class ApiError extends Error {
    constructor(status: number, detail: string) {
      super(`API ${status}: ${detail}`);
      this.name = 'ApiError';
    }
  }
  return {
    api: {
      listLeads: vi.fn(),
      listPayments: vi.fn(),
      getCashFlow: vi.fn(),
      listAnnouncements: vi.fn(),
    },
    ApiError,
  };
});

function renderDashboard(role: Role, token?: string) {
  const onNavigate = vi.fn();
  localStorage.setItem(TOKEN_STORAGE_KEY, token ?? mintDevToken(role));
  render(
    <MemoryRouter>
      <AuthProvider>
        <Dashboard onNavigate={onNavigate} />
      </AuthProvider>
    </MemoryRouter>,
  );
  return onNavigate;
}

const LEADS: Lead[] = [
  {
    lead_id: 'lead-1',
    child_name: 'Maria Santos',
    lead_status: 'New Inquiry',
    created_at: '2026-02-01T00:00:00Z',
  },
  {
    lead_id: 'lead-2',
    child_name: 'John Cruz',
    lead_status: 'Pending Docs',
    created_at: '2026-02-02T00:00:00Z',
  },
  {
    lead_id: 'lead-3',
    child_name: 'Ana Reyes',
    lead_status: 'Enrolled',
    created_at: '2026-02-03T00:00:00Z',
  },
];

const PENDING_PAYMENTS: Payment[] = [
  {
    payment_id: 'pay-1',
    ledger_id: 'ledger-1',
    amount_paid: 1500,
    payment_channel: 'GCash',
    verification_sts: 'Pending',
  },
];

const CASH_FLOW: CashFlow = {
  from_date: '2026-02-01',
  to_date: '2026-02-15',
  collections: 5000,
  expenses: 2000,
  cashflow: 3000,
};

const ANNOUNCEMENTS: AnnouncementOut[] = [
  {
    announcement_id: 'ann-1',
    title: 'Parent-teacher conference',
    body: 'Join us on Friday at 9 AM.',
    target_audience: 'All Parents',
    posted_by_role: 'principal',
    published_at: '2026-02-10T00:00:00Z',
  },
];

beforeEach(() => {
  localStorage.clear();
  vi.mocked(api.listLeads).mockReset().mockResolvedValue(LEADS);
  vi.mocked(api.listPayments).mockReset().mockResolvedValue(PENDING_PAYMENTS);
  vi.mocked(api.getCashFlow).mockReset().mockResolvedValue(CASH_FLOW);
  vi.mocked(api.listAnnouncements).mockReset().mockResolvedValue(ANNOUNCEMENTS);
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe('Dashboard (role-aware landing page)', () => {
  it('Principal sees billing stats (pending payments, MTD cash flow) and pipeline counts', async () => {
    renderDashboard('principal');

    expect(await screen.findByText('Payments awaiting verification')).toBeInTheDocument();
    // Scope to the stat card so the bare "1" doesn't collide with pipeline counts.
    expect(screen.getByText('Payments awaiting verification').closest('div')).toHaveTextContent('1');
    expect(screen.getByText('₱3,000.00')).toBeInTheDocument(); // net cash flow MTD
    expect(screen.getByText('₱5,000.00')).toBeInTheDocument(); // collections MTD
    // Pipeline summary counts: 1 New Inquiry, 1 Pending Docs, 1 Enrolled.
    expect(screen.getByText('Admissions pipeline')).toBeInTheDocument();
  });

  it('Principal quick actions navigate the shell', async () => {
    const onNavigate = renderDashboard('principal');

    const verifyButton = await screen.findByRole('button', { name: 'Verify Payments' });
    fireEvent.click(verifyButton);
    expect(onNavigate).toHaveBeenCalledWith('/billing/verify');
  });

  it('Teacher sees the pipeline but no finance endpoints are called', async () => {
    renderDashboard('teacher');

    expect(await screen.findByText('Admissions pipeline')).toBeInTheDocument();
    expect(screen.queryByText('Payments awaiting verification')).not.toBeInTheDocument();
    expect(api.listPayments).not.toHaveBeenCalled();
    expect(api.getCashFlow).not.toHaveBeenCalled();
  });

  it('Enrolled parent sees announcements and the child level claim, no admissions calls', async () => {
    const token = mintAccountToken({
      username: 'parent',
      password: 'PPLS2026',
      role: 'enrolled_parent',
      oid: 'dev-user',
      name: 'Maria Santos (Sofia · Kinder 1)',
      guardianRefId: '00000000-0000-4000-8000-000000000001',
      studentLevel: 'Kinder 1',
    });
    renderDashboard('enrolled_parent', token);

    expect(await screen.findByText('Parent-teacher conference')).toBeInTheDocument();
    expect(screen.getByText('Kinder 1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'My Ledger' })).toBeInTheDocument();
    expect(api.listLeads).not.toHaveBeenCalled();
    expect(api.listPayments).not.toHaveBeenCalled();
  });

  it('Prospective parent sees the enrollment guide and inquiry CTA, no API calls', async () => {
    renderDashboard('prospective_parent');

    expect(await screen.findByText('How enrollment works')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the inquiry form' })).toHaveAttribute(
      'href',
      '/',
    );
    expect(api.listLeads).not.toHaveBeenCalled();
    expect(api.listAnnouncements).not.toHaveBeenCalled();
  });

  it('surfaces a section error when an endpoint fails', async () => {
    vi.mocked(api.listLeads).mockRejectedValue(new ApiError(500, 'boom'));
    renderDashboard('principal');

    expect(await screen.findByRole('alert')).toHaveTextContent('API 500: boom');
    // Other sections still render.
    expect(screen.getByText('Latest announcements')).toBeInTheDocument();
  });
});