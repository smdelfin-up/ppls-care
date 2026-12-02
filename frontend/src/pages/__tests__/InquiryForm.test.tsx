import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '../../api/client';
import InquiryForm from '../InquiryForm';

vi.mock('../../api/client', () => {
  class ApiError extends Error {
    constructor(status: number, detail: string) {
      super(`API ${status}: ${detail}`);
      this.name = 'ApiError';
    }
  }
  return { api: { createInquiry: vi.fn() }, ApiError };
});

afterEach(() => {
  cleanup();
  vi.mocked(api.createInquiry).mockReset();
});

function renderForm() {
  return render(
    <MemoryRouter>
      <InquiryForm />
    </MemoryRouter>,
  );
}

const VALID = {
  'Parent / guardian name': 'Juan Dela Cruz',
  'Contact number': '0917 123 4567',
  'How did you hear about us?': 'Facebook',
  'Target level': 'Kinder 1',
};

function fillValid() {
  for (const [label, value] of Object.entries(VALID)) {
    // Labels carry a trailing " *" marker, so match by prefix.
    const matcher = new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`);
    fireEvent.change(screen.getByLabelText(matcher), { target: { value } });
  }
}

describe('InquiryForm (P-6.3, QA-01)', () => {
  it('shows inline errors and does not call the API when the form is empty', () => {
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Submit inquiry' }));

    expect(screen.getByText('Parent / guardian name is required.')).toBeInTheDocument();
    expect(screen.getByText('Contact number is required.')).toBeInTheDocument();
    expect(screen.getByText('How did you hear about us? is required.')).toBeInTheDocument();
    expect(screen.getByText('Target level is required.')).toBeInTheDocument();
    expect(api.createInquiry).not.toHaveBeenCalled();
  });

  it('submits a valid inquiry and shows the tracking UUID (201 UX)', async () => {
    const leadId = '9f8b7c6d-4a2e-4c1b-9d3f-0a1b2c3d4e5f';
    vi.mocked(api.createInquiry).mockResolvedValue({ lead_id: leadId });

    renderForm();
    fillValid();
    fireEvent.click(screen.getByRole('button', { name: 'Submit inquiry' }));

    expect(await screen.findByText(leadId)).toBeInTheDocument();
    expect(screen.getByText('Inquiry received!')).toBeInTheDocument();
    expect(api.createInquiry).toHaveBeenCalledWith({
      name: 'Juan Dela Cruz',
      contact: '0917 123 4567',
      source: 'Facebook',
      level_of_interest: 'Kinder 1',
    });
  });

  it('shows the server error message when the API rejects the inquiry', async () => {
    vi.mocked(api.createInquiry).mockRejectedValue(new ApiError(429, 'Too Many Requests'));

    renderForm();
    fillValid();
    fireEvent.click(screen.getByRole('button', { name: 'Submit inquiry' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('API 429: Too Many Requests');
  });
});