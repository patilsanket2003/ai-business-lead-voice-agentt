import { ChangeEvent, FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Play,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
  UserPlus,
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

interface ManualLeadDraft {
  name: string;
  phone: string;
  email: string;
  company: string;
  position: string;
  location: string;
  summary: string;
  extraKey: string;
  extraValue: string;
}

const EMPTY_MANUAL_DRAFT: ManualLeadDraft = {
  name: '',
  phone: '',
  email: '',
  company: '',
  position: '',
  location: '',
  summary: '',
  extraKey: '',
  extraValue: '',
};

type EntryMode = 'manual' | 'paste' | 'upload';

export function BatchSheetPage() {
  const navigate = useNavigate();
  const [entryMode, setEntryMode] = useState<EntryMode>('manual');
  const [batchName, setBatchName] = useState(
    `Zodiac Batch — ${new Date().toLocaleDateString('en-IN')}`,
  );
  const [manual, setManual] = useState<ManualLeadDraft>(EMPTY_MANUAL_DRAFT);
  const [pastedText, setPastedText] = useState('');
  const [rows, setRows] = useState<ParsedLeadRow[]>([]);
  const [summary, setSummary] = useState<ParseResponse['summary'] | null>(null);
  const [loading, setLoading] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function validateWithServer(candidateRows: ParsedLeadRow[], preserveSkipForValid = false) {
    const data = await apiRequest<ParseResponse>('/api/leads/validate', {
      method: 'POST',
      body: JSON.stringify({ rows: candidateRows }),
    });
    const nextRows = data.rows.map((r, i) => ({
      ...r,
      skip:
        preserveSkipForValid && candidateRows[i]
          ? candidateRows[i].skip && !r.valid
            ? true
            : candidateRows[i].skip
          : !r.valid,
    }));
    setRows(nextRows);
    setSummary(data.summary);
    return nextRows;
  }

  function buildManualCandidateRow(index: number): ParsedLeadRow {
    const extra: Record<string, string> = {};
    if (manual.extraKey.trim() && manual.extraValue.trim()) {
      extra[manual.extraKey.trim()] = manual.extraValue.trim();
    }
    return validateRowClient({
      row_index: index,
      name: manual.name.trim(),
      phone: manual.phone.trim(),
      email: manual.email.trim(),
      company: manual.company.trim(),
      position: manual.position.trim(),
      location: manual.location.trim(),
      summary: manual.summary.trim(),
      extra,
      valid: false,
      is_duplicate: false,
      is_dnc: false,
      errors: [],
      warnings: [],
      skip: false,
    });
  }

  async function handleAddManualLead(e: FormEvent, launchAfterAdd = false) {
    e.preventDefault();
    setError(null);

    if (!manual.name.trim() || !manual.phone.trim()) {
      setError('Please enter both Lead Name and Contact Phone Number.');
      return;
    }

    setLoading(true);
    try {
      const candidate = buildManualCandidateRow(rows.length);
      const nextRows = await validateWithServer([...rows, candidate], true);
      const addedRow = nextRows[nextRows.length - 1];
      setManual(EMPTY_MANUAL_DRAFT);

      if (launchAfterAdd) {
        if (!addedRow?.valid) {
          setError(
            addedRow?.errors.join(' · ') || 'The entered lead has validation errors. Fix it below before launching.',
          );
          return;
        }
        await launchBatch(nextRows);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to validate manual lead');
    } finally {
      setLoading(false);
    }
  }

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
      if (rows.length > 0) {
        await validateWithServer([...rows, ...data.rows], true);
      } else {
        setRows(data.rows);
        setSummary(data.summary);
      }
      setPastedText('');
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
      if (rows.length > 0) {
        await validateWithServer([...rows, ...data.rows], true);
      } else {
        setRows(data.rows);
        setSummary(data.summary);
      }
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
    if (nextRows.length === 0) {
      setSummary(null);
      return;
    }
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
        if (field === 'skip') {
          return updated;
        }
        const validated = validateRowClient(updated);
        // If user fixes an invalid row inline, un-skip it automatically so it joins Start Batch
        if (!row.valid && validated.valid) {
          validated.skip = false;
        }
        return validated;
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

  function removeRow(idx: number) {
    setRows((prev) => {
      const next = prev
        .filter((_, i) => i !== idx)
        .map((r, i) => ({ ...r, row_index: i }));
      recomputeSummary(next);
      return next;
    });
  }

  function clearAllRows() {
    setRows([]);
    setSummary(null);
    setError(null);
  }

  async function handleRevalidate() {
    if (!rows.length) return;
    setError(null);
    setLoading(true);
    try {
      await validateWithServer(rows, true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Validation failed');
    } finally {
      setLoading(false);
    }
  }

  async function launchBatch(targetRows: ParsedLeadRow[]) {
    setError(null);
    setStarting(true);
    try {
      const res = await apiRequest<{ batch: { id: string } }>('/api/batches', {
        method: 'POST',
        body: JSON.stringify({
          name: batchName.trim() || 'Untitled Batch',
          rows: targetRows,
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
            Add leads manually one-by-one, paste from Excel / Google Sheets, or upload CSV, XLSX, or PDF. Indian numbers normalize to +91.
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

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, borderBottom: '1px solid var(--border)', paddingBottom: 14 }}>
          <button
            type="button"
            className={`btn ${entryMode === 'manual' ? 'btn-primary' : ''}`}
            onClick={() => setEntryMode('manual')}
          >
            <UserPlus size={15} />
            Add Manually
          </button>
          <button
            type="button"
            className={`btn ${entryMode === 'paste' ? 'btn-primary' : ''}`}
            onClick={() => setEntryMode('paste')}
          >
            <FileSpreadsheet size={15} />
            Paste Excel / Sheets
          </button>
          <button
            type="button"
            className={`btn ${entryMode === 'upload' ? 'btn-primary' : ''}`}
            onClick={() => setEntryMode('upload')}
          >
            <Upload size={15} />
            Upload CSV / XLSX / PDF
          </button>
        </div>

        {entryMode === 'manual' && (
          <form onSubmit={(e) => handleAddManualLead(e, false)} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
              <div>
                <label className="label" htmlFor="manual-name">Full Name *</label>
                <input
                  id="manual-name"
                  className="input"
                  placeholder="e.g. Aarav Mehta"
                  value={manual.name}
                  onChange={(e) => setManual((p) => ({ ...p, name: e.target.value }))}
                  required
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-phone">Contact Number *</label>
                <input
                  id="manual-phone"
                  className="input mono"
                  placeholder="e.g. 9876543210 or +919876543210"
                  value={manual.phone}
                  onChange={(e) => setManual((p) => ({ ...p, phone: e.target.value }))}
                  required
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-email">Email</label>
                <input
                  id="manual-email"
                  type="email"
                  className="input"
                  placeholder="aarav@company.in"
                  value={manual.email}
                  onChange={(e) => setManual((p) => ({ ...p, email: e.target.value }))}
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-company">Company</label>
                <input
                  id="manual-company"
                  className="input"
                  placeholder="e.g. Acme Technologies"
                  value={manual.company}
                  onChange={(e) => setManual((p) => ({ ...p, company: e.target.value }))}
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-position">Position / Role</label>
                <input
                  id="manual-position"
                  className="input"
                  placeholder="e.g. VP Human Resources"
                  value={manual.position}
                  onChange={(e) => setManual((p) => ({ ...p, position: e.target.value }))}
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-location">Location</label>
                <input
                  id="manual-location"
                  className="input"
                  placeholder="e.g. Mumbai"
                  value={manual.location}
                  onChange={(e) => setManual((p) => ({ ...p, location: e.target.value }))}
                />
              </div>
            </div>

            <div>
              <label className="label" htmlFor="manual-summary">Call Context / Summary</label>
              <input
                id="manual-summary"
                className="input"
                placeholder="e.g. Hiring 5 React developers this quarter; discussed staffing support"
                value={manual.summary}
                onChange={(e) => setManual((p) => ({ ...p, summary: e.target.value }))}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
              <div>
                <label className="label" htmlFor="manual-extra-key">Custom Field Name (Optional)</label>
                <input
                  id="manual-extra-key"
                  className="input"
                  placeholder="e.g. Source / Industry"
                  value={manual.extraKey}
                  onChange={(e) => setManual((p) => ({ ...p, extraKey: e.target.value }))}
                />
              </div>
              <div>
                <label className="label" htmlFor="manual-extra-val">Custom Field Value (Optional)</label>
                <input
                  id="manual-extra-val"
                  className="input"
                  placeholder="e.g. LinkedIn / Manufacturing"
                  value={manual.extraValue}
                  onChange={(e) => setManual((p) => ({ ...p, extraValue: e.target.value }))}
                />
              </div>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
              <button type="submit" className="btn btn-primary" disabled={loading || starting}>
                <Plus size={15} />
                {loading ? 'Adding...' : 'Add Lead to Batch'}
              </button>
              <button
                type="button"
                className="btn"
                disabled={loading || starting || !manual.name.trim() || !manual.phone.trim()}
                onClick={(e) => handleAddManualLead(e as unknown as FormEvent, true)}
              >
                <Play size={15} />
                {starting ? 'Starting...' : 'Add & Start Batch Now'}
              </button>
              <button
                type="button"
                className="btn"
                onClick={addEmptyRow}
              >
                <Plus size={15} />
                Add Blank Table Row
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => setManual(EMPTY_MANUAL_DRAFT)}
              >
                Clear Form
              </button>
            </div>
          </form>
        )}

        {entryMode === 'paste' && (
          <div>
            <label className="label" htmlFor="paste-box">
              Paste Rows from Excel / Google Sheets
            </label>
            <textarea
              id="paste-box"
              className="textarea mono"
              rows={5}
              placeholder={'Name\tPhone\tEmail\tCompany\tPosition\tLocation\tSummary\nAarav Mehta\t9876543210\taarav@acme.in\tAcme Tech\tVP HR\tMumbai\tHiring 5 React devs'}
              value={pastedText}
              onChange={(e) => setPastedText(e.target.value)}
            />
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 12 }}>
              <button className="btn btn-primary" onClick={handleParsePaste} disabled={loading || !pastedText.trim()}>
                <FileSpreadsheet size={15} />
                {loading ? 'Parsing...' : rows.length > 0 ? 'Append Pasted Rows' : 'Load Pasted Data'}
              </button>
              <button className="btn" onClick={addEmptyRow}>
                <Plus size={15} />
                Add Row
              </button>
            </div>
          </div>
        )}

        {entryMode === 'upload' && (
          <div
            className="card-elevated"
            style={{
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'center',
              alignItems: 'center',
              textAlign: 'center',
              borderStyle: 'dashed',
              padding: 32,
            }}
          >
            <Upload size={26} style={{ color: 'var(--accent)', marginBottom: 10 }} />
            <div style={{ fontWeight: 500, fontSize: 15 }}>Upload CSV, XLSX, or PDF</div>
            <div className="muted" style={{ fontSize: 13, margin: '6px 0 16px' }}>
              Extra columns automatically save to lead metadata. {rows.length > 0 ? 'Uploaded rows will append to your current batch.' : ''}
            </div>
            <label className="btn btn-primary" style={{ cursor: 'pointer' }}>
              {loading ? 'Parsing File...' : 'Choose File'}
              <input
                type="file"
                accept=".csv,.tsv,.xlsx,.xls,.pdf"
                onChange={handleFileUpload}
                style={{ display: 'none' }}
              />
            </label>
          </div>
        )}
      </div>

      {summary && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <span className="badge">Total: {summary.total}</span>
          <span className="badge badge-ok">Valid: {summary.valid}</span>
          <span className="badge badge-danger">Flagged: {summary.invalid}</span>
          <span className="badge badge-warn">Duplicates: {summary.duplicates}</span>
          <span className="badge badge-danger">Do Not Call: {summary.do_not_call}</span>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button className="btn" onClick={addEmptyRow}>
              <Plus size={14} />
              Add Row
            </button>
            <button className="btn" onClick={handleRevalidate} disabled={loading}>
              <RefreshCw size={14} />
              Re-validate Edits
            </button>
            <button className="btn" onClick={clearAllRows}>
              <Trash2 size={14} />
              Clear Sheet
            </button>
          </div>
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
                  <th>Remove</th>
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
                      {r.extra && Object.keys(r.extra).length > 0 && (
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
                          {Object.entries(r.extra).map(([k, v]) => (
                            <span key={k} className="badge" style={{ fontSize: 10 }}>
                              {k}: {String(v)}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn"
                        aria-label={`Remove row ${idx + 1}`}
                        onClick={() => removeRow(idx)}
                      >
                        <Trash2 size={14} />
                      </button>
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
              onClick={() => launchBatch(rows)}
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

