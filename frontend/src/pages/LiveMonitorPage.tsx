import React, { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import type { SortingState } from "@tanstack/react-table";
import { ArrowUpDown, Columns3, Download, Pause, Play, Search } from "lucide-react";
import type { RequestRecord } from "../types/guardian";
import {
  computeRiskLevel,
  downloadTextFile,
  exportRequestsCsv,
  formatInt,
  formatLatency,
  formatTimestamp,
  formatUsd,
} from "../lib/format";
import { Button, EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";

interface LiveMonitorPageProps {
  history: RequestRecord[];
  autoRefresh: boolean;
  onToggleAutoRefresh: () => void;
  onSelectRequest: (req: RequestRecord) => void;
}

const columnHelper = createColumnHelper<RequestRecord>();

export const LiveMonitorPage: React.FC<LiveMonitorPageProps> = ({
  history,
  autoRefresh,
  onToggleAutoRefresh,
  onSelectRequest,
}) => {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [providerFilter, setProviderFilter] = useState("ALL");
  const [sorting, setSorting] = useState<SortingState>([{ id: "created_at", desc: true }]);
  const [pageSize, setPageSize] = useState(50);
  const [showColPicker, setShowColPicker] = useState(false);
  const [hiddenCols, setHiddenCols] = useState<Record<string, boolean>>({});

  const providers = useMemo(
    () => Array.from(new Set(history.map((r) => r.provider).filter(Boolean))).sort(),
    [history],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return history.filter((r) => {
      if (statusFilter !== "ALL" && r.status !== statusFilter) return false;
      if (providerFilter !== "ALL" && r.provider !== providerFilter) return false;
      if (!q) return true;
      return `${r.id} ${r.agent_id} ${r.project} ${r.provider} ${r.final_model} ${r.original_model} ${r.trace_id} ${r.reason}`
        .toLowerCase()
        .includes(q);
    });
  }, [history, providerFilter, search, statusFilter]);

  const columns = useMemo(
    () => [
      columnHelper.accessor("created_at", {
        header: "Timestamp",
        cell: (info) => (
          <span className="font-mono-tech text-[11.5px] text-[var(--text-secondary)] whitespace-nowrap">
            {formatTimestamp(info.getValue())}
          </span>
        ),
      }),
      columnHelper.accessor((row) => `${row.provider} / ${row.final_model}`, {
        id: "provider_model",
        header: "Provider & Model",
        cell: (info) => (
          <div className="min-w-0">
            <div className="text-[12.5px] font-medium text-[var(--text-primary)]">{info.row.original.provider}</div>
            <div className="font-mono-tech text-[11px] text-[var(--text-secondary)] truncate max-w-[180px]">
              {info.row.original.final_model}
            </div>
          </div>
        ),
      }),
      columnHelper.accessor("agent_id", {
        header: "Agent / App",
        cell: (info) => (
          <div>
            <div className="text-[12.5px] font-medium text-[var(--text-primary)]">{info.getValue()}</div>
            <div className="text-[11px] text-[var(--text-muted)]">{info.row.original.project}</div>
          </div>
        ),
      }),
      columnHelper.accessor("tokens", {
        header: "In / Out Tokens",
        cell: (info) => (
          <span className="font-mono-tech tabular-nums text-[12px] text-[var(--text-secondary)]">
            {formatInt(info.row.original.input_tokens)} / {formatInt(info.row.original.output_tokens)}
          </span>
        ),
      }),
      columnHelper.accessor("final_cost_usd", {
        header: "Cost",
        cell: (info) => (
          <div className="text-right">
            <div className="font-mono-tech tabular-nums font-medium text-[var(--text-primary)]">
              {formatUsd(info.getValue())}
            </div>
            {info.row.original.saved_usd > 0 && (
              <div className="font-mono-tech tabular-nums text-[10.5px] text-[var(--status-healthy)]">
                -{formatUsd(info.row.original.saved_usd)}
              </div>
            )}
          </div>
        ),
      }),
      columnHelper.accessor("latency_ms", {
        header: "Latency",
        cell: (info) => (
          <span className="font-mono-tech tabular-nums text-[12px] text-[var(--text-secondary)]">
            {formatLatency(info.getValue())}
          </span>
        ),
      }),
      columnHelper.accessor("phylax_actions", {
        header: "Policy Decision",
        cell: (info) => (
          <span className="font-mono-tech text-[11px] text-[var(--text-secondary)] truncate block max-w-[160px]">
            {info.getValue() || info.row.original.status}
          </span>
        ),
      }),
      columnHelper.display({
        id: "risk",
        header: "Risk",
        cell: (info) => <StatusBadge status={computeRiskLevel(info.row.original)} />,
      }),
      columnHelper.accessor("status", {
        header: "Status",
        cell: (info) => <StatusBadge status={info.getValue()} />,
      }),
    ],
    [],
  );

  const visibleColumns = useMemo(
    () => columns.filter((c) => !hiddenCols[String(c.id ?? (c as { accessorKey?: string }).accessorKey)]),
    [columns, hiddenCols],
  );

  const displayedData = useMemo(() => filtered.slice(0, pageSize), [filtered, pageSize]);

  const table = useReactTable({
    data: displayedData,
    columns: visibleColumns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div className="space-y-4">
      <Panel>
        <PanelHeader
          title="Live AI Traffic Monitor"
          subtitle={`Showing ${displayedData.length} of ${filtered.length} matching requests. Click any row to open the non-disruptive inspection drawer.`}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant={autoRefresh ? "primary" : "secondary"} onClick={onToggleAutoRefresh}>
                {autoRefresh ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                {autoRefresh ? "Pause Stream" : "Resume Live"}
              </Button>
              <Button size="sm" variant="secondary" onClick={() => exportRequestsCsv(filtered)}>
                <Download className="w-3.5 h-3.5" /> CSV
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  downloadTextFile(
                    `phylax-requests-${new Date().toISOString().slice(0, 10)}.json`,
                    JSON.stringify(filtered, null, 2),
                    "application/json",
                  )
                }
              >
                <Download className="w-3.5 h-3.5" /> JSON
              </Button>
            </div>
          }
        />

        {/* Filter Toolbar */}
        <div className="flex flex-wrap items-center gap-2.5 pb-3.5 border-b border-[var(--border-subtle)]">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-3 top-2.5" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search request ID, agent, model, trace, or policy reason…"
              aria-label="Filter requests"
              className="w-full h-8 pl-8 pr-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
            />
          </div>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] text-[var(--text-primary)]"
          >
            <option value="ALL">All Statuses</option>
            <option value="ALLOWED">ALLOWED</option>
            <option value="DOWNGRADED">DOWNGRADED</option>
            <option value="FLAGGED">FLAGGED</option>
            <option value="BLOCKED">BLOCKED</option>
            <option value="KILLED">KILLED</option>
          </select>

          <select
            aria-label="Filter by provider"
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] text-[var(--text-primary)]"
          >
            <option value="ALL">All Providers</option>
            {providers.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>

          <div className="relative">
            <Button size="sm" variant="secondary" onClick={() => setShowColPicker((s) => !s)}>
              <Columns3 className="w-3.5 h-3.5" /> Columns
            </Button>
            {showColPicker && (
              <div className="tr-modal absolute right-0 mt-1.5 w-48 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-secondary)] shadow-[var(--shadow-elevated)] p-2.5 z-30 space-y-1.5">
                {columns.map((c) => {
                  const colId = String(c.id ?? (c as { accessorKey?: string }).accessorKey);
                  const visible = !hiddenCols[colId];
                  return (
                    <label key={colId} className="flex items-center gap-2 text-[12px] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={visible}
                        onChange={() => setHiddenCols((prev) => ({ ...prev, [colId]: !prev[colId] }))}
                      />
                      <span>{String(c.header)}</span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Sticky Header Table */}
        {displayedData.length === 0 ? (
          <div className="mt-4">
            <EmptyState
              icon={<Search className="w-6 h-6" />}
              title="No matching telemetry records"
              description="Clear search filters or send AI traffic through the OpenAI-compatible gateway."
            />
          </div>
        ) : (
          <div className="mt-3 max-h-[600px] overflow-auto border border-[var(--border-subtle)] rounded-[6px]">
            <table className="w-full text-left border-collapse text-[12.5px]">
              <thead className="sticky top-0 z-10 bg-[var(--bg-elevated)] border-b border-[var(--border-subtle)]">
                {table.getHeaderGroups().map((hg) => (
                  <tr key={hg.id}>
                    {hg.headers.map((header) => (
                      <th
                        key={header.id}
                        onClick={header.column.getToggleSortingHandler()}
                        className="py-2.5 px-3 text-[11.5px] font-semibold text-[var(--text-secondary)] whitespace-nowrap cursor-pointer select-none hover:text-[var(--text-primary)]"
                      >
                        <span className="inline-flex items-center gap-1">
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          <ArrowUpDown className="w-3 h-3 opacity-50" />
                        </span>
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
              <tbody>
                {table.getRowModel().rows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => onSelectRequest(row.original)}
                    className="tr-hover border-b border-[var(--border-subtle)]/60 hover:bg-[var(--bg-elevated)] cursor-pointer"
                  >
                    {row.getVisibleCells().map((cell) => (
                      <td key={cell.id} className="py-2.5 px-3 align-middle">
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {filtered.length > pageSize && (
          <div className="mt-3 flex items-center justify-between text-[12px] text-[var(--text-secondary)]">
            <span>
              Loaded {displayedData.length} of {filtered.length} rows
            </span>
            <Button size="sm" variant="secondary" onClick={() => setPageSize((s) => s + 50)}>
              Load 50 more
            </Button>
          </div>
        )}
      </Panel>
    </div>
  );
};
