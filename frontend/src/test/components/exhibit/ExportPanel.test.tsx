import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import ExportPanel from '../../../components/exhibit/ExportPanel/ExportPanel';
import { downloadFromApi } from '../../../lib/download';

vi.mock('../../../lib/download', () => ({ downloadFromApi: vi.fn() }));
const download = vi.mocked(downloadFromApi);

const BASE = '/organizations/org-1/exhibit/exhibitions/ex-1/exports';

function panel(walls: string[] = []) {
  return render(<ExportPanel organizationId="org-1" exhibitionId="ex-1" walls={walls} />);
}

describe('ExportPanel', () => {
  beforeEach(() => {
    download.mockReset();
    download.mockResolvedValue(undefined);
  });

  it('asks for each document at its own address', async () => {
    const user = userEvent.setup();
    panel(['north']);
    for (const button of screen.getAllByRole('button')) {
      await user.click(button);
    }
    expect(download.mock.calls.map(([path]) => path.replace(`${BASE}/`, '')).sort()).toEqual([
      'elevation-pdf',
      'execution-pack/budget-csv',
      'execution-pack/checklist-pdf',
      'execution-pack/object-list-csv',
      'execution-pack/object-list-pdf',
      'execution-pack/shipment-pdf',
      'installation-spec',
      'object-checklist',
    ]);
  });

  it('offers the wall documents only where objects hang on walls', async () => {
    const user = userEvent.setup();
    const { unmount } = panel();
    expect(screen.queryByText('Elevation Drawings')).not.toBeInTheDocument();
    expect(screen.queryByText('Installation Specifications')).not.toBeInTheDocument();
    expect(screen.getAllByRole('button')).toHaveLength(6);
    unmount();

    panel(['north', 'south']);
    await user.selectOptions(screen.getByLabelText('Wall Selection'), 'south');
    await user.click(screen.getByRole('button', { name: 'Export Elevation PDF' }));
    expect(download).toHaveBeenCalledWith(
      `${BASE}/elevation-pdf`,
      { wall_id: 'south', scale: 50, include_dimensions: true },
      'elevation-drawings.pdf'
    );
  });

  it('shows why a download failed, and clears it on the next try', async () => {
    const user = userEvent.setup();
    download.mockRejectedValueOnce(new Error('Exhibition not found'));
    panel();
    const button = screen.getAllByRole('button')[0];
    await user.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('Exhibition not found');
    await user.click(button);
    expect(await screen.findByText('Downloaded!')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
