import { ChangeEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Play,
  Plus,
  RefreshCw,
  Upload,
} from 'lucide-react';
import { apiDownload, apiRequest } from '../lib/api';
import { ParsedLeadRow } from '../lib/types';

interface ParseResponse {
  rows: ParsedLeadRow[];
  summary: {
    total: number;
    valid: number;
    invalid: number;
    duplicates: number;
    do_not_call: number;
  };
}

export function BatchSheetPage() {
  const navigate = useNavigate();
  const [batchName, setBatchName] = useState(
    `Zodiac Batch — ${new Date().toLocaleDateString('en-IN')}`,
  );
  const [pastedText, setPastedText] = useState('');
  const [rows, setRows] = useState<ParsedLeadRow[]>([]);
  const [summary, setSummary] = useState<ParseResponse['summary'] | null>(null);
  const [loading, setLoading] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleParsePaste() {
    if (!pastedText.trim()) return;
    setError(null);
    setLoading(true);
    try {
      const form = new FormData();
      form.append('pasted_text', pastedText);
      const data = await apiRequest<ParseResponse>('/api/leads/parse', {
        method: 'POST',
        body: form,
      });
      setRows(data.rows);
      setSummary(data.summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to parse pasted rows');
    } finally {
      setLoading(false);
    }
  }

  async function handleFileUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setLoading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const data = await apiRequest<ParseResponse>('/api/leads/parse', {
        method: 'POST',
        body: form,
      });
      setRows(data.rows);
      setSummary(data.summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to parse file');
    } finally {
      setLoading(false);
      e.target.value = '';
    }
  }

  function validateRowClient(row: ParsedLeadRow): ParsedLeadRow {
    const errors: string[] = [];
    const name = row.name.trim();
    const digits = row.phone.replace(/[^\d+]/g, '');
    const email = row.email.trim();

    if (!name) errors.push('Missing name');
    if (!digits) {
      errors.push('Missing phone number');
    } else {
      const cleanDigits = digits.replace(/^\+/, '');
      if (cleanDigits.length < 10 || cleanDigits.length > 15) {
        errors.push('Invalid phone number');
      }
    }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      errors.push('Invalid email format');
    }
    if (row.is_dnc) errors.push('Number is on Do Not Call list');

    return {
      ...row,
      errors,
      valid: errors.length === 0,
    };
  }

  function recomputeSummary(nextRows: ParsedLeadRow[]) {
    setSummary({
      total: nextRows.length,
      valid: nextRows.filter((r) => r.valid).length,
      invalid: nextRows.filter((r) => !r.valid).length,
      duplicates: nextRows.filter((r) => r.is_duplicate).length,
      do_not_call: nextRows.filter((r) => r.is_dnc).length,
    });
  }

  function updateCell(idx: number, field: keyof ParsedLeadRow, value: string | boolean) {
    setRows((prev) => {
      const next = prev.map((row, i) => {
        if (i !== idx) return row;
        const updated = { ...row, [field]: value };
        if (field === 'phone') {
          updated.is_dnc = false;
          updated.is_duplicate = false;
        }
        return field === 'skip' ? updated : validateRowClient(updated);
      });
      recomputeSummary(next);
      return next;
    });
  }

  function addEmptyRow() {
    setRows((prev) => {
      const next = [
        ...prev,
        {
          row_index: prev.length,
          name: '',
          phone: '',
          email: '',
          company: '',
          position: '',
          location: '',
          summary: '',
          extra: {},
          valid: false,
          is_duplicate: false,
          is_dnc: false,
          errors: ['Missing name', 'Missing phone number'],
          warnings: [],
          skip: false,
        },
      ];
      recomputeSummary(next);
      return next;
    });
  }

  async function handleRevalidate() {
    if (!rows.length) return;
    setError(null);
    setLoading(true);
    try {
      const data = await apiRequest<ParseResponse>('/api/leads/validate', {
        method: 'POST',
        body: JSON.stringify({ rows }),
      });
      // Preserve explicit skip choices for valid rows
      setRows(
        data.rows.map((r, i) => ({
          ...r,
          skip: rows[i]?.skip && !r.valid ? true : rows[i]?.skip ?? !r.valid,
        })),
      );
      setSummary(data.summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Validation failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleStartBatch() {
    setError(null);
    setStarting(true);
    try {
      const res = await apiRequest<{ batch: { id: string } }>('/api/batches', {
        method: 'POST',
        body: JSON.stringify({
          name: batchName.trim() || 'Untitled Batch',
          rows,
          start_immediately: true,
        }),
      });
      navigate(`/run/${res.batch.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start batch');
    } finally {
      setStarting(false);
    }
  }

  const readyCount = rows.filter((r) => r.valid && !r.skip).length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <header style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
        <div>
          <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
            Batch Lead Sheet
          </h1>
          <p className="muted" style={{ margin: '6px 0 0', fontSize: 14 }}>
            Paste from Excel / Google Sheets or upload CSV, XLSX, or PDF. Indian numbers normalize to +91.
          </p>
        </div>

        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          <button
            className="btn"
            disabled={!rows.length}
            onClick={() => apiDownload('/api/leads/export/csv', 'zodiac-batch-sheet.csv', { title: batchName, rows })}
          >
            <Download size={15} />
            CSV
          </button>
          <button
            className="btn"
            disabled={!rows.length}
            onClick={() => apiDownload('/api/leads/export/pdf', 'zodiac-batch-sheet.pdf', { title: batchName, rows })}
          >
            <Download size={15} />
            PDF
          </button>
        </div>
      </header>

      <div
        className="card"
        style={{
          display: 'grid',
          gridTemplateColumns: '1fr 280px',
          gap: 20,
          alignItems: 'stretch',
        }}
      >
        <div>
          <label className="label" htmlFor="paste-box">
            Paste Rows from Excel / Google Sheets
          </label>
          <textarea
            id="paste-box"
            className="textarea mono"
            rows={4}
            placeholder={'Name\tPhone\tEmail\tCompany\tPosition\tLocation\tSummary\nAarav Mehta\t9876543210\taarav@acme.in\tAcme Tech\tVP HR\tMumbai\tHiring 5 React devs'}
            value={pastedText}
            onChange={(e) => setPastedText(e.target.value)}
          />
          <div style={{ display: 'flex', gap: 10, marginTop: 10 }}>
            <button className="btn btn-primary" onClick={handleParsePaste} disabled={loading || !pastedText.trim()}>
              <FileSpreadsheet size={15} />
              {loading ? 'Parsing...' : 'Load Pasted Data'}
            </button>
            <button className="btn" onClick={addEmptyRow}>
              <Plus size={15} />
              Add Row
            </button>
          </div>
        </div>

        <div
          className="card-elevated"
          style={{
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'center',
            alignItems: 'center',
            textAlign: 'center',
            borderStyle: 'dashed',
          }}
        >
          <Upload size={24} style={{ color: 'var(--accent)', marginBottom: 10 }} />
          <div style={{ fontWeight: 500, fontSize: 14 }}>Upload CSV, XLSX, or PDF</div>
          <div className="muted" style={{ fontSize: 12, margin: '4px 0 14px' }}>
            Extra columns automatically save to lead metadata
          </div>
          <label className="btn" style={{ cursor: 'pointer' }}>
            Choose File
            <input
              type="file"
              accept=".csv,.tsv,.xlsx,.xls,.pdf"
              onChange={handleFileUpload}
              style={{ display: 'none' }}
            />
          </label>
        </div>
      </div>

      {summary && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <span className="badge">Total: {summary.total}</span>
          <span className="badge badge-ok">Valid: {summary.valid}</span>
          <span className="badge badge-danger">Flagged: {summary.invalid}</span>
          <span className="badge badge-warn">Duplicates: {summary.duplicates}</span>
          <span className="badge badge-danger">Do Not Call: {summary.do_not_call}</span>
          <button className="btn" style={{ marginLeft: 'auto' }} onClick={handleRevalidate} disabled={loading}>
            <RefreshCw size={14} />
            Re-validate Edits
          </button>
        </div>
      )}

      {error && (
        <div
          className="card"
          style={{
            borderColor: 'rgba(248, 113, 113, 0.4)',
            background: 'rgba(248, 113, 113, 0.08)',
            color: 'var(--danger)',
            padding: 14,
          }}
        >
          {error}
        </div>
      )}

      {rows.length > 0 && (
        <>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Skip</th>
                  <th>Status</th>
                  <th>Name</th>
                  <th>Phone (+91)</th>
                  <th>Email</th>
                  <th>Company</th>
                  <th>Position</th>
                  <th>Location</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, idx) => (
                  <tr
                    key={idx}
                    style={{
                      opacity: r.skip ? 0.5 : 1,
                      background: !r.valid ? 'rgba(248, 113, 113, 0.04)' : undefined,
                    }}
                  >
                    <td>
                      <input
                        type="checkbox"
                        checked={r.skip}
                        onChange={(e) => updateCell(idx, 'skip', e.target.checked)}
                      />
                    </td>
                    <td style={{ minWidth: 165 }}>
                      {r.valid ? (
                        <span className="badge badge-ok">
                          <CheckCircle2 size={12} /> Ready
                        </span>
                      ) : (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span className="badge badge-danger">
                            <AlertTriangle size={12} /> {r.is_dnc ? 'DNC' : 'Needs Fix'}
                          </span>
                          <span style={{ fontSize: 11, color: 'var(--danger)' }}>
                            {r.errors.join(' · ')}
                          </span>
                        </div>
                      )}
                      {r.warnings.length > 0 && (
                        <div style={{ fontSize: 11, color: 'var(--warn)', marginTop: 3 }}>
                          {r.warnings.join(' · ')}
                        </div>
                      )}
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 130 }}
                        value={r.name}
                        onChange={(e) => updateCell(idx, 'name', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input mono"
                        style={{ minWidth: 145 }}
                        value={r.phone}
                        onChange={(e) => updateCell(idx, 'phone', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 170 }}
                        value={r.email}
                        onChange={(e) => updateCell(idx, 'email', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 140 }}
                        value={r.company}
                        onChange={(e) => updateCell(idx, 'company', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 130 }}
                        value={r.position}
                        onChange={(e) => updateCell(idx, 'position', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 110 }}
                        value={r.location}
                        onChange={(e) => updateCell(idx, 'location', e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        className="input"
                        style={{ minWidth: 190 }}
                        value={r.summary}
                        onChange={(e) => updateCell(idx, 'summary', e.target.value)}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div
            className="card"
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 16,
            }}
          >
            <div style={{ flex: 1, minWidth: 240 }}>
              <label className="label" htmlFor="batch-name">
                Batch Name
              </label>
              <input
                id="batch-name"
                className="input"
                value={batchName}
                onChange={(e) => setBatchName(e.target.value)}
              />
            </div>

            <button
              className="btn btn-primary btn-lg"
              disabled={readyCount === 0 || starting}
              onClick={handleStartBatch}
            >
              <Play size={17} />
              {starting ? 'Launching Calls...' : `Start Batch (${readyCount} Ready Leads)`}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

