/**
 * ExportPanel - an exhibition's documents to download
 *
 * - Elevation drawings and installation specifications, where objects have
 *   been placed on walls
 * - Object checklist, for the installation
 * - Execution Pack: Checklist PDF, Shipment PDF, Object List CSV/PDF, Budget CSV
 */
import { useState, useId } from 'react';
import Checkbox from '../../Checkbox';
import { useTimeouts } from '../../../hooks/useTimeouts';
import { getFriendlyErrorMessage } from '../../../lib/apiClient';
import { downloadFromApi } from '../../../lib/download';
import { FileDown, Ruler, ClipboardList, Wrench, Loader2, Check, AlertCircle, Package, Truck, DollarSign, List } from 'lucide-react';

interface ExportPanelProps {
  exhibitionId: string;
  organizationId: string;
  /** The walls objects hang on. Placements are made over the API; without any
      there is nothing to draw, so the two wall documents are not offered. */
  walls: string[];
}

type ExportKey =
  | 'elevation'
  | 'installation'
  | 'objectChecklist'
  | 'checklistPdf'
  | 'shipmentPdf'
  | 'objectListCsv'
  | 'objectListPdf'
  | 'budgetCsv';

interface ExportState {
  loading: boolean;
  success: boolean;
  error: string | null;
}

const IDLE: ExportState = { loading: false, success: false, error: null };

export default function ExportPanel({ exhibitionId, organizationId, walls }: ExportPanelProps) {
  const fieldId = useId();
  const timeouts = useTimeouts();
  const [selectedWall, setSelectedWall] = useState<string | 'all'>('all');
  const [scale, setScale] = useState(50);
  const [includeDimensions, setIncludeDimensions] = useState(true);
  const [checklistPhase, setChecklistPhase] = useState<string>('');
  const [includeLineItems, setIncludeLineItems] = useState(true);
  const [states, setStates] = useState<Partial<Record<ExportKey, ExportState>>>({});

  const setState = (key: ExportKey, state: ExportState) => setStates((prev) => ({ ...prev, [key]: state }));
  const stateOf = (key: ExportKey) => states[key] ?? IDLE;

  const handleExport = async (key: ExportKey) => {
    const requests = {
      elevation: ['elevation-pdf', 'elevation-drawings.pdf', {
        wall_id: selectedWall === 'all' ? null : selectedWall,
        scale,
        include_dimensions: includeDimensions,
      }],
      installation: ['installation-spec', 'installation-specifications.pdf', {}],
      objectChecklist: ['object-checklist', 'object-checklist.pdf', {}],
      checklistPdf: ['execution-pack/checklist-pdf', 'task-checklist.pdf', {
        phase: checklistPhase || null,
        include_completed: true,
      }],
      shipmentPdf: ['execution-pack/shipment-pdf', 'shipments.pdf', {}],
      objectListCsv: ['execution-pack/object-list-csv', 'object-list.csv', {}],
      objectListPdf: ['execution-pack/object-list-pdf', 'object-list.pdf', {}],
      budgetCsv: ['execution-pack/budget-csv', 'budget.csv', { include_line_items: includeLineItems }],
    } as const satisfies Record<ExportKey, readonly [path: string, fallbackName: string, body: Record<string, unknown>]>;
    const [path, fallbackName, body] = requests[key];

    timeouts.cancel(key);
    setState(key, { ...IDLE, loading: true });
    try {
      await downloadFromApi(
        `/organizations/${organizationId}/exhibit/exhibitions/${exhibitionId}/exports/${path}`,
        body,
        fallbackName,
      );
      setState(key, { ...IDLE, success: true });
      timeouts.schedule(() => setState(key, IDLE), 3000, key);
    } catch (error) {
      setState(key, { ...IDLE, error: getFriendlyErrorMessage(error) });
    }
  };

  return (
    <div className="bg-parchment rounded-lg shadow-sm border border-fog overflow-hidden">
      <div className="px-4 py-3 border-b border-fog bg-mist">
        <h3 className="font-medium text-ink flex items-center gap-2">
          <FileDown className="w-4 h-4" />
          Export Documents
        </h3>
      </div>

      <div className="p-4 space-y-6">
        {walls.length > 0 && (
          <>
            {/* Elevation PDF */}
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-ink">
                <Ruler className="w-4 h-4 text-forest" />
                <span className="font-medium">Elevation Drawings</span>
              </div>
              <p className="text-sm text-ink/60">
                Wall-by-wall scaled drawings with artwork positions and dimensions.
              </p>

              <div className="space-y-2">
                <div>
                  <label htmlFor={`${fieldId}-wall-selection`} className="text-xs text-ink/70">Wall Selection</label>
                  <select id={`${fieldId}-wall-selection`}
                    value={selectedWall}
                    onChange={(e) => setSelectedWall(e.target.value)}
                    className="w-full mt-1 px-3 py-2 border border-fog rounded-lg text-sm"
                  >
                    <option value="all">All Walls</option>
                    {walls.map((wall) => (
                      <option key={wall} value={wall}>
                        {wall}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor={`${fieldId}-scale`} className="text-xs text-ink/70">Scale</label>
                  <select id={`${fieldId}-scale`}
                    value={scale}
                    onChange={(e) => setScale(Number(e.target.value))}
                    className="w-full mt-1 px-3 py-2 border border-fog rounded-lg text-sm"
                  >
                    <option value={20}>1:20 (Large)</option>
                    <option value={50}>1:50 (Standard)</option>
                    <option value={100}>1:100 (Small)</option>
                  </select>
                </div>

                <label htmlFor={`${fieldId}-include-dimension-lines`} className="flex items-center gap-2 text-sm">
                  <Checkbox id={`${fieldId}-include-dimension-lines`}
                    checked={includeDimensions}
                    onChange={(e) => setIncludeDimensions(e.target.checked)}
                  />
                  <span>Include dimension lines</span>
                </label>
              </div>

              <ExportButton
                onClick={() => handleExport('elevation')}
                state={stateOf('elevation')}
                label="Export Elevation PDF"
              />
            </div>

            <hr className="border-fog" />

            {/* Installation Spec */}
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-ink">
                <Wrench className="w-4 h-4 text-forest" />
                <span className="font-medium">Installation Specifications</span>
              </div>
              <p className="text-sm text-ink/60">
                Mounting heights, hardware requirements, and wall preparation notes.
              </p>

              <ExportButton
                onClick={() => handleExport('installation')}
                state={stateOf('installation')}
                label="Export Installation Spec"
              />
            </div>

            <hr className="border-fog" />
          </>
        )}

        {/* Object Checklist */}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-ink">
            <ClipboardList className="w-4 h-4 text-forest" />
            <span className="font-medium">Object Checklist</span>
          </div>
          <p className="text-sm text-ink/60">
            Every object in the exhibition with a box to tick, and lines to sign off the installation.
          </p>

          <ExportButton
            onClick={() => handleExport('objectChecklist')}
            state={stateOf('objectChecklist')}
            label="Export Object Checklist"
          />
        </div>

        <hr className="border-fog" />

        {/* Execution Pack */}
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-ink">
            <Package className="w-4 h-4 text-forest" />
            <span className="font-medium">Execution Pack</span>
          </div>
          <p className="text-sm text-ink/60">
            Documents for exhibition logistics and execution.
          </p>

          {/* Checklist PDF */}
          <div className="space-y-2 pl-6 border-l-2 border-fog">
            <div className="flex items-center gap-2 text-sm text-ink">
              <ClipboardList className="w-3.5 h-3.5 text-forest" />
              <span className="font-medium">Task Checklist</span>
            </div>
            <p className="text-xs text-ink/60">
              Tasks grouped by phase with status and due dates.
            </p>

            <div>
              <label htmlFor={`${fieldId}-filter-by-phase`} className="text-xs text-ink/70">Filter by Phase</label>
              <select id={`${fieldId}-filter-by-phase`}
                value={checklistPhase}
                onChange={(e) => setChecklistPhase(e.target.value)}
                className="w-full mt-1 px-3 py-1.5 border border-fog rounded-lg text-sm"
              >
                <option value="">All Phases</option>
                <option value="planning">Planning</option>
                <option value="pre_install">Pre-Install</option>
                <option value="install">Install</option>
                <option value="open">Open</option>
                <option value="close">Close</option>
                <option value="deinstall">Deinstall</option>
                <option value="travel">Travel</option>
              </select>
            </div>

            <ExportButton
              onClick={() => handleExport('checklistPdf')}
              state={stateOf('checklistPdf')}
              label="Export Checklist PDF"
            />
          </div>

          {/* Shipment Summary PDF */}
          <div className="space-y-2 pl-6 border-l-2 border-fog">
            <div className="flex items-center gap-2 text-sm text-ink">
              <Truck className="w-3.5 h-3.5 text-forest" />
              <span className="font-medium">Shipment Summary</span>
            </div>
            <p className="text-xs text-ink/60">
              Carriers, tracking numbers and dates, grouped by direction.
            </p>

            <ExportButton
              onClick={() => handleExport('shipmentPdf')}
              state={stateOf('shipmentPdf')}
              label="Export Shipment PDF"
            />
          </div>

          {/* Object List */}
          <div className="space-y-2 pl-6 border-l-2 border-fog">
            <div className="flex items-center gap-2 text-sm text-ink">
              <List className="w-3.5 h-3.5 text-forest" />
              <span className="font-medium">Object List</span>
            </div>
            <p className="text-xs text-ink/60">
              Every object in the exhibition with its lender, packing notes and status.
            </p>

            <div className="flex gap-2">
              <div className="flex-1">
                <ExportButton
                  onClick={() => handleExport('objectListCsv')}
                  state={stateOf('objectListCsv')}
                  label="CSV"
                />
              </div>
              <div className="flex-1">
                <ExportButton
                  onClick={() => handleExport('objectListPdf')}
                  state={stateOf('objectListPdf')}
                  label="PDF"
                />
              </div>
            </div>
          </div>

          {/* Budget CSV */}
          <div className="space-y-2 pl-6 border-l-2 border-fog">
            <div className="flex items-center gap-2 text-sm text-ink">
              <DollarSign className="w-3.5 h-3.5 text-forest" />
              <span className="font-medium">Budget Export</span>
            </div>
            <p className="text-xs text-ink/60">
              Category totals and line items with estimated vs actual.
            </p>

            <label htmlFor={`${fieldId}-include-line-items`} className="flex items-center gap-2 text-sm">
              <Checkbox id={`${fieldId}-include-line-items`}
                checked={includeLineItems}
                onChange={(e) => setIncludeLineItems(e.target.checked)}
              />
              <span>Include line items</span>
            </label>

            <ExportButton
              onClick={() => handleExport('budgetCsv')}
              state={stateOf('budgetCsv')}
              label="Export Budget CSV"
            />
          </div>
        </div>
      </div>
    </div>
  );
}

function ExportButton({
  onClick,
  state,
  label,
}: {
  onClick: () => void;
  state: ExportState;
  label: string;
}) {
  return (
    <div>
      <button
        type="button"
        onClick={onClick}
        disabled={state.loading}
        className={`w-full flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
          state.success
            ? 'bg-semantic-success text-parchment'
            : state.error
            ? 'bg-semantic-error/10 text-semantic-error border border-semantic-error/30'
            : 'bg-forest text-parchment hover:bg-forest/90'
        } disabled:opacity-50 disabled:cursor-not-allowed`}
      >
        {state.loading ? (
          <>
            <Loader2 className="w-4 h-4 animate-spin" />
            Generating...
          </>
        ) : state.success ? (
          <>
            <Check className="w-4 h-4" />
            Downloaded!
          </>
        ) : state.error ? (
          <>
            <AlertCircle className="w-4 h-4" />
            {label}
          </>
        ) : (
          <>
            <FileDown className="w-4 h-4" />
            {label}
          </>
        )}
      </button>
      {state.error && <p role="alert" className="mt-1 text-xs text-semantic-error">{state.error}</p>}
    </div>
  );
}
