import { useState, useEffect, useCallback } from 'react';
import { X, RefreshCw, Download } from 'lucide-react';
import { previewConnectorData } from '../lib/api';
import type { CatalogObject, PreviewResult } from '../lib/api';
import { useAccessibleModal, getModalAriaProps } from '../hooks/useAccessibleModal';
import { ModalPortal } from './ModalPortal';

interface DataPreviewModalProps {
  onClose: () => void;
  instanceId: string;
  object: CatalogObject;
}

/** How many rows the preview shows: a look at the data, not a way through all of it. */
const ROWS = 100;

const textOf = (value: unknown): string =>
  value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value);

export default function DataPreviewModal({ onClose, instanceId, object }: DataPreviewModalProps) {
  const { modalRef, titleId, descriptionId } = useAccessibleModal({
    isOpen: true,
    onClose,
    titlePrefix: 'data-preview-modal',
  });
  const [data, setData] = useState<PreviewResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      setData(await previewConnectorData(instanceId, object, ROWS));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load preview');
    } finally {
      setLoading(false);
    }
  }, [instanceId, object]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleExportCSV = () => {
    if (!data || data.rows.length === 0) return;

    const cell = (text: string) => (/[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text);
    const csv = [data.columns, ...data.rows.map((row) => data.columns.map((col) => textOf(row[col])))]
      .map((line) => line.map(cell).join(','))
      .join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${object.name}_preview.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <ModalPortal>
    {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- backdrop click-to-dismiss; Escape closes via useAccessibleModal */}
    <div
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-ink/50"
      onClick={onClose}
    >
      {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
      <div
        ref={modalRef}
        {...getModalAriaProps(titleId, descriptionId)}
        className="bg-parchment rounded-lg shadow-xl w-full max-w-6xl max-h-[90vh] flex flex-col m-4"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-lichen flex items-center justify-between">
          <div>
            <h2 id={titleId} className="m-0 text-lg font-semibold text-ink">
              Preview: {object.name}
            </h2>
            {data && (
              <p id={descriptionId} className="mt-1 mb-0 text-sm text-archive">
                {data.truncated ? `The first ${data.rows.length.toLocaleString()} rows; there are more` : `${data.rows.length} rows`}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            {data && data.rows.length > 0 && (
              <button
                onClick={handleExportCSV}
                className="px-4 py-2 border border-stone rounded-sm bg-parchment text-sm text-ink hover:bg-stone/20 transition-colors inline-flex items-center gap-1.5"
              >
                <Download size={14} aria-hidden="true" />
                Export CSV
              </button>
            )}
            <button
              onClick={loadData}
              disabled={loading}
              className="p-2 border border-stone rounded-sm bg-parchment text-archive hover:bg-stone/20 transition-colors"
              aria-label="Refresh data"
            >
              <RefreshCw size={18} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            </button>
            <button
              onClick={onClose}
              className="p-2 border border-stone rounded-sm bg-parchment text-archive hover:bg-stone/20 transition-colors"
              aria-label="Close dialog"
            >
              <X size={18} aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-hidden">
          {loading && !data && (
            <div className="flex items-center justify-center h-64">
              <RefreshCw size={32} className="text-bark animate-spin" />
            </div>
          )}

          {error && (
            <div className="p-6">
              <div className="bg-semantic-error/10 border border-semantic-error/30 rounded-sm p-4 text-semantic-error">
                {error}
              </div>
            </div>
          )}

          {data && (
            <div className="overflow-auto h-full">
              <table className="w-full text-sm">
                <thead className="bg-parchment sticky top-0">
                  <tr>
                    <th className="px-3 py-2 text-left text-xs font-medium text-archive uppercase tracking-wider border-b border-lichen bg-stone/30">
                      #
                    </th>
                    {data.columns.map((col) => (
                      <th
                        key={col}
                        className="px-3 py-2 text-left text-xs font-medium text-archive uppercase tracking-wider border-b border-lichen bg-parchment whitespace-nowrap"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-lichen">
                  {data.rows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-parchment">
                      <td className="px-3 py-2 text-archive text-xs bg-stone border-r border-lichen">
                        {idx + 1}
                      </td>
                      {data.columns.map((col) => (
                        <td
                          key={col}
                          className="px-3 py-2 text-ink whitespace-nowrap max-w-xs truncate"
                          title={textOf(row[col])}
                        >
                          {row[col] === null ? (
                            <span className="text-archive italic">null</span>
                          ) : typeof row[col] === 'object' ? (
                            <span className="font-mono text-xs text-bark">
                              {JSON.stringify(row[col])}
                            </span>
                          ) : (
                            String(row[col])
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>

              {data.rows.length === 0 && (
                <div className="text-center py-12 text-archive">
                  No data found
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
    </ModalPortal>
  );
}
