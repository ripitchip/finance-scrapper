'use client';

import { Fragment, useState, useEffect, useRef, useCallback } from 'react';
import { 
  UploadCloud, 
  FileText, 
  Download, 
  LogOut, 
  Loader2, 
  AlertCircle, 
  CheckCircle2, 
  Clock, 
  TrendingUp,
  Trash2,
  Terminal,
  ChevronDown,
  Pause,
  Play
} from 'lucide-react';

interface User {
  sub: string;
  email?: string;
  name?: string;
  groups: string[];
  permissions: string[];
}

interface Job {
  id: string;
  filename: string;
  enrichment_mode: 'full' | 'boursorama';
  status: string;
  error?: string;
  total_funds: number;
  processed_funds: number;
  progress: number;
  current_fund: string;
  logs: string;
  created_at: string;
  updated_at: string;
}

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL !== undefined ? process.env.NEXT_PUBLIC_BACKEND_URL : 'http://localhost:8000';

const getErrorMessage = (error: unknown, fallback: string) =>
  error instanceof Error ? error.message : fallback;

export default function Home() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState('');
  
  // Dashboard states
  const [jobs, setJobs] = useState<Job[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [enrichmentMode, setEnrichmentMode] = useState<'full' | 'boursorama'>('full');
  const [dashboardError, setDashboardError] = useState('');
  const [expandedJob, setExpandedJob] = useState<string | null>(null);
  const [deletingJob, setDeletingJob] = useState<string | null>(null);
  const [pausingJob, setPausingJob] = useState<string | null>(null);
  const [resumingJob, setResumingJob] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const hasActiveJobs = jobs.some(job => ['pending', 'running'].includes(job.status));

  useEffect(() => {
    fetch(`${BACKEND_URL}/api/me`, { credentials: 'include' })
      .then(async response => {
        if (response.ok) setUser(await response.json());
      })
      .catch(() => setAuthError("L'API n'est pas joignable"))
      .finally(() => setLoading(false));
  }, []);

  // Fetch jobs
  const fetchJobs = useCallback(async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/api/imports`, { credentials: 'include' });

      if (!res.ok) {
        throw new Error('Impossible de charger les importations');
      }

      const data = await res.json();
      setJobs(data);
    } catch (error: unknown) {
      setDashboardError(getErrorMessage(error, 'Une erreur est survenue'));
    }
  }, []);

  // Poll jobs if there are any running/pending jobs
  useEffect(() => {
    if (!user || !user.permissions.includes('imports:read')) return;
    const initialFetch = window.setTimeout(fetchJobs, 0);

    const interval = setInterval(() => {
      fetchJobs();
    }, hasActiveJobs ? 1000 : 4000);

    return () => {
      clearTimeout(initialFetch);
      clearInterval(interval);
    };
  }, [user, fetchJobs, hasActiveJobs]);

  const handleLogin = () => window.location.assign(`${BACKEND_URL}/login`);
  const handleLogout = () => window.location.assign(`${BACKEND_URL}/logout`);

  // Upload file
  const handleFileUpload = async (file: File) => {
    if (!user?.permissions.includes('imports:write')) {
      setDashboardError("Votre groupe Keycloak n'autorise pas l'import de fichiers.");
      return;
    }
    setIsUploading(true);
    setDashboardError('');

    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('enrichment_mode', enrichmentMode);

      const res = await fetch(`${BACKEND_URL}/api/imports`, {
        method: 'POST',
        credentials: 'include',
        body: formData
      });

      if (!res.ok) {
        const errText = await res.text();
        throw new Error(errText || 'Erreur lors du dépôt du fichier');
      }

      // Refresh list
      await fetchJobs();
    } catch (error: unknown) {
      setDashboardError(getErrorMessage(error, "Erreur lors de l'upload"));
    } finally {
      setIsUploading(false);
    }
  };

  const onFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      handleFileUpload(e.target.files[0]);
    }
  };

  const handleDownload = async (jobId: string, filename: string) => {
    try {
      const res = await fetch(`${BACKEND_URL}/api/imports/${jobId}/download`, {
        credentials: 'include'
      });

      if (!res.ok) throw new Error('Erreur de téléchargement');

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename.replace(/\.[^/.]+$/, "") + "-enriched.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (error: unknown) {
      alert(getErrorMessage(error, 'Erreur de téléchargement'));
    }
  };

  const handleDelete = async (job: Job) => {
    if (!window.confirm(`Supprimer l’enrichissement « ${job.filename} » et ses fichiers ?`)) return;
    setDeletingJob(job.id);
    setDashboardError('');
    try {
      const res = await fetch(`${BACKEND_URL}/api/imports/${job.id}`, {
        method: 'DELETE',
        credentials: 'include'
      });
      if (!res.ok) {
        const payload = await res.json().catch(() => null);
        throw new Error(payload?.detail || 'Suppression impossible');
      }
      setJobs(current => current.filter(item => item.id !== job.id));
    } catch (error: unknown) {
      setDashboardError(getErrorMessage(error, 'Suppression impossible'));
    } finally {
      setDeletingJob(null);
    }
  };

  const handlePause = async (job: Job) => {
    setPausingJob(job.id);
    setDashboardError('');
    try {
      const res = await fetch(`${BACKEND_URL}/api/imports/${job.id}/pause`, {
        method: 'POST',
        credentials: 'include'
      });
      if (!res.ok) {
        const payload = await res.json().catch(() => null);
        throw new Error(payload?.detail || 'Mise en pause impossible');
      }
      await fetchJobs();
    } catch (error: unknown) {
      setDashboardError(getErrorMessage(error, 'Mise en pause impossible'));
    } finally {
      setPausingJob(null);
    }
  };

  const handleResume = async (job: Job) => {
    setResumingJob(job.id);
    setDashboardError('');
    try {
      const res = await fetch(`${BACKEND_URL}/api/imports/${job.id}/resume`, {
        method: 'POST',
        credentials: 'include'
      });
      if (!res.ok) {
        const payload = await res.json().catch(() => null);
        throw new Error(payload?.detail || 'Reprise impossible');
      }
      await fetchJobs();
    } catch (error: unknown) {
      setDashboardError(getErrorMessage(error, 'Reprise impossible'));
    } finally {
      setResumingJob(null);
    }
  };

  if (loading && !user) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
        <Loader2 style={{ animation: 'spin 1s linear infinite', color: '#3b82f6' }} size={40} />
      </div>
    );
  }

  // LOGIN PAGE
  if (!user) {
    return (
      <div className="auth-wrapper">
        <div className="auth-card glass">
          <div className="auth-header">
            <h1 className="logo" style={{ justifyContent: 'center', marginBottom: '1rem' }}>
              <TrendingUp size={28} /> Finance Advisor
            </h1>
            <h2 className="auth-title">Connexion</h2>
            <p className="auth-subtitle">
              Accédez à votre conseiller financier avec votre compte Keycloak.
            </p>
          </div>

          {authError && (
            <div className="error-banner">
              <AlertCircle size={16} />
              <span>{authError}</span>
            </div>
          )}

          <button onClick={handleLogin} className="btn btn-primary" style={{ width: '100%', marginTop: '1rem' }}>
            Se connecter avec Keycloak
          </button>
        </div>
      </div>
    );
  }

  // DASHBOARD PAGE
  return (
    <div className="app-container">
      <header className="glass">
        <h1 className="logo">
          <TrendingUp size={24} /> Finance Advisor
        </h1>
        <div className="user-badge">
          <span className="user-email">{user.email || user.name || user.sub}</span>
          <button className="btn btn-danger" onClick={handleLogout}>
            <LogOut size={16} /> Se déconnecter
          </button>
        </div>
      </header>

      {user.permissions.length === 0 && (
        <div className="error-banner">
          <AlertCircle size={18} />
          <span>
            Aucun accès attribué. Groupes Keycloak reçus : {user.groups.join(', ') || 'aucun'}.
          </span>
        </div>
      )}

      {dashboardError && (
        <div className="error-banner">
          <AlertCircle size={18} />
          <span>{dashboardError}</span>
        </div>
      )}

      <div className="dashboard-grid">
        {/* File upload section */}
        <div className="upload-card glass">
          <h2 className="card-title">
            <UploadCloud size={20} style={{ color: '#3b82f6' }} /> Importer un fichier
          </h2>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginBottom: '1.5rem' }}>
            Déposez vos fichiers au format CSV, Excel (.xlsx, .xlsm) ou PDF contenant des codes ISIN.
          </p>

          <div className="mode-selector" role="radiogroup" aria-label="Mode d’enrichissement">
            <button
              type="button"
              className={`mode-option ${enrichmentMode === 'full' ? 'mode-option-active' : ''}`}
              onClick={() => setEnrichmentMode('full')}
              aria-pressed={enrichmentMode === 'full'}
            >
              <strong>Boursorama + Quantalys</strong>
              <span>Données complètes et historique 5 ans</span>
            </button>
            <button
              type="button"
              className={`mode-option ${enrichmentMode === 'boursorama' ? 'mode-option-active' : ''}`}
              onClick={() => setEnrichmentMode('boursorama')}
              aria-pressed={enrichmentMode === 'boursorama'}
            >
              <strong>Boursorama seul</strong>
              <span>Plus rapide : note et niveau de risque</span>
            </button>
          </div>

          <div
            className="dropzone"
            onClick={() => user.permissions.includes('imports:write') && fileInputRef.current?.click()}
            aria-disabled={!user.permissions.includes('imports:write')}
          >
            <UploadCloud size={40} style={{ color: 'var(--text-secondary)' }} />
            <div>
              <p className="dropzone-text" style={{ fontWeight: 500, color: 'var(--text-primary)' }}>
                {user.permissions.includes('imports:write')
                  ? 'Cliquez pour choisir un fichier'
                  : 'Import non autorisé pour votre groupe'}
              </p>
              <p className="dropzone-text" style={{ fontSize: '0.8rem', marginTop: '0.25rem' }}>
                CSV, XLSX, XLSM ou PDF
              </p>
            </div>
            <input 
              type="file" 
              ref={fileInputRef}
              onChange={onFileChange}
              className="file-input"
              accept=".csv,.xlsx,.xlsm,.pdf"
            />
          </div>

          {isUploading && (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '0.5rem', marginTop: '1.5rem' }}>
              <Loader2 style={{ animation: 'spin 1s linear infinite', color: '#3b82f6' }} size={18} />
              <span style={{ fontSize: '0.9rem' }}>Traitement du fichier...</span>
            </div>
          )}
        </div>

        {/* Jobs list section */}
        <div className="content-card glass">
          <h2 className="card-title">
            <FileText size={20} style={{ color: '#8b5cf6' }} /> Vos enrichissements
          </h2>

          {jobs.length === 0 ? (
            <div className="empty-state">
              <FileText size={48} style={{ opacity: 0.3 }} />
              <p>Aucun fichier importé pour le moment.</p>
              <p style={{ fontSize: '0.85rem' }}>Importez un fichier ISIN pour commencer l&apos;enrichissement.</p>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="jobs-table">
                <thead>
                  <tr>
                    <th>Fichier</th>
                    <th>Date</th>
                    <th>Statut</th>
                    <th>Progression</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <Fragment key={job.id}>
                    <tr>
                      <td style={{ fontWeight: 500 }}>
                        {job.filename}
                        <span className="job-mode">
                          {job.enrichment_mode === 'boursorama'
                            ? 'Boursorama seul'
                            : 'Boursorama + Quantalys'}
                        </span>
                      </td>
                      <td style={{ color: 'var(--text-secondary)' }}>
                        {new Date(job.created_at).toLocaleDateString('fr-FR', {
                          day: '2-digit',
                          month: '2-digit',
                          year: 'numeric',
                          hour: '2-digit',
                          minute: '2-digit'
                        })}
                      </td>
                      <td>
                        <span className={`badge badge-${job.status}`}>
                          {job.status === 'succeeded' && <CheckCircle2 size={12} />}
                          {job.status === 'running' && <Loader2 style={{ animation: 'spin 1s linear infinite' }} size={12} />}
                          {job.status === 'pending' && <Clock size={12} />}
                          {job.status === 'paused' && <Pause size={12} />}
                          {job.status === 'failed' && <AlertCircle size={12} />}
                          {job.status}
                        </span>
                        {job.error && (
                          <div style={{ fontSize: '0.75rem', color: 'var(--accent-red)', marginTop: '0.25rem' }}>
                            {job.error}
                          </div>
                        )}
                      </td>
                      <td className="progress-cell">
                        <div className="progress-heading">
                          <span>{job.progress}%</span>
                          {job.total_funds > 0 && (
                            <span>{job.processed_funds}/{job.total_funds}</span>
                          )}
                        </div>
                        <div
                          className="progress-track"
                          role="progressbar"
                          aria-label={`Progression de ${job.filename}`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={job.progress}
                        >
                          <div className="progress-fill" style={{ width: `${job.progress}%` }} />
                        </div>
                        {job.current_fund && <span className="current-fund">{job.current_fund}</span>}
                      </td>
                      <td>
                        <div className="job-actions">
                        {['pending', 'running'].includes(job.status) && (
                          <button
                            className="btn btn-secondary btn-sm"
                            onClick={() => handlePause(job)}
                            disabled={pausingJob === job.id}
                          >
                            {pausingJob === job.id
                              ? <Loader2 className="spin" size={14} />
                              : <Pause size={14} />}
                            Pause
                          </button>
                        )}
                        {job.status === 'paused' && (
                          <button
                            className="btn btn-secondary btn-sm"
                            onClick={() => handleResume(job)}
                            disabled={resumingJob === job.id}
                          >
                            {resumingJob === job.id
                              ? <Loader2 className="spin" size={14} />
                              : <Play size={14} />}
                            Reprendre
                          </button>
                        )}
                        {job.status === 'succeeded' && (
                          <button 
                            className="btn btn-secondary btn-sm"
                            onClick={() => handleDownload(job.id, job.filename)}
                          >
                            <Download size={14} /> Télécharger
                          </button>
                        )}
                        {job.logs && (
                          <button
                            className="btn btn-secondary btn-icon"
                            onClick={() => setExpandedJob(expandedJob === job.id ? null : job.id)}
                            aria-expanded={expandedJob === job.id}
                            aria-label="Afficher le journal"
                            title="Afficher le journal"
                          >
                            <Terminal size={15} />
                            <ChevronDown
                              size={13}
                              className={expandedJob === job.id ? 'chevron-open' : ''}
                            />
                          </button>
                        )}
                        <button
                          className="btn btn-danger btn-icon"
                          onClick={() => handleDelete(job)}
                          disabled={['pending', 'running'].includes(job.status) || deletingJob === job.id}
                          aria-label="Supprimer l’enrichissement"
                          title={
                            ['pending', 'running'].includes(job.status)
                              ? 'Attendez la fin du traitement'
                              : 'Supprimer l’enrichissement'
                          }
                        >
                          {deletingJob === job.id
                            ? <Loader2 className="spin" size={15} />
                            : <Trash2 size={15} />}
                        </button>
                        </div>
                      </td>
                    </tr>
                    {expandedJob === job.id && (
                      <tr key={`${job.id}-logs`} className="log-row">
                        <td colSpan={5}>
                          <div className="job-log">
                            <div className="job-log-title">
                              <Terminal size={14} /> Journal du traitement
                            </div>
                            <pre>{job.logs}</pre>
                          </div>
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
