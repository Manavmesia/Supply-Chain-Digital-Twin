import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { eventsApi, inventoryApi } from '../services/api';
import type { EventRecord } from '../types';
import {
  AlertTriangle,
  Zap,
  Activity,
  Search,
  Plus,
  ChevronDown,
  ChevronRight,
  Clock,
  Sparkles,
  ArrowRight,
} from 'lucide-react';
import { formatTimeAgo } from '../utils/formatters';
import { BusinessDataView } from '../components/common/BusinessDataView';
import { keyboardButton, useEscapeKey } from '../utils/a11y';

const EXCEPTION_TYPES = [
  'DeliveryDelayed',
  'InventoryLow',
  'QualityAlertRaised',
  'CarrierDelayed',
  'WarehouseStockout',
  'SupplierUnavailable',
  'AnomalyDetected',
];

const getExceptionSummary = (ev: EventRecord): {
  title: string;
  details: string;
  linkText?: string;
  linkTo?: string;
  secondaryLinkText?: string;
  secondaryLinkTo?: string;
} => {
  const p = ev.payload || {};
  switch (ev.event_type) {
    case 'InventoryLow':
    case 'WarehouseStockout':
      return {
        title: `Low Stock: ${p.product_name || p.sku || 'SKU'}`,
        details: `Stock: ${p.available_qty ?? 0} / Buffer: ${p.safety_stock ?? 0} at ${p.warehouse_name || 'Warehouse'}`,
        linkText: 'View Inventory',
        linkTo: '/inventory',
        secondaryLinkText: 'View PO',
        secondaryLinkTo: '/procurement',
      };
    case 'DeliveryDelayed':
    case 'CarrierDelayed':
      return {
        title: `Delay: ${p.location || 'Corridor'}`,
        details: typeof p.description === 'string' ? p.description : 'Shipment delayed; rerouting underway.',
        linkText: 'Track Shipment',
        linkTo: '/shipments',
      };
    case 'QualityAlertRaised':
      return {
        title: `Quality Alert: ${p.defect_type || 'Defect'}`,
        details: typeof p.defect_type === 'string' ? `Flagged: ${p.defect_type} on ${p.product_name || 'batch'}.` : `Inspection flagged for ${p.product_name || 'batch'}.`,
        linkText: 'View Orders',
        linkTo: '/orders',
      };
    default:
      return {
        title: `${ev.event_type}`,
        details: typeof p.description === 'string' ? p.description : (typeof p.reason === 'string' ? p.reason : 'Exception reported.'),
      };
  }
};

export const ControlTowerPage: React.FC = () => {
  const [events, setEvents] = useState<EventRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [selectedType, setSelectedType] = useState('all');
  const [filterExceptionsOnly, setFilterExceptionsOnly] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [showDeclareModal, setShowDeclareModal] = useState(false);
  const [isScanning, setIsScanning] = useState(false);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Modal form states
  const [formType, setFormType] = useState('DeliveryDelayed');
  const [formSource, setFormSource] = useState('Operator-Cockpit');
  const [formLocation, setFormLocation] = useState('Newark Distribution Center');
  const [formDescription, setFormDescription] = useState('Severe transit bottleneck detected by regional control hub.');
  const [submitting, setSubmitting] = useState(false);

  const isMountedRef = useRef(true);

  const loadEvents = useCallback(async (isSilent = false) => {
    try {
      const res = await eventsApi.list({ limit: 100 });
      if (isMountedRef.current) {
        setEvents(res.items || []);
      }
    } catch (err) {
      console.error('Failed to load events:', err);
    } finally {
      if (isMountedRef.current && !isSilent) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    let ignore = false;
    isMountedRef.current = true;
    eventsApi.list({ limit: 100 }).then((res) => {
      if (!ignore && isMountedRef.current) {
        setEvents(res.items || []);
        setLoading(false);
      }
    }).catch((err) => {
      console.error('Failed to load events:', err);
      if (!ignore && isMountedRef.current) setLoading(false);
    });
    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') {
        void loadEvents(true);
      }
    }, 3500);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void loadEvents(true);
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      ignore = true;
      isMountedRef.current = false;
      clearInterval(interval);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [loadEvents]);

  const handleAutonomousScan = async () => {
    setIsScanning(true);
    setActionNotice(null);
    try {
      const res = await inventoryApi.runAutonomousScan();
      setActionNotice(res.message);
      await loadEvents(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionNotice(`Scan failed: ${msg}`);
    } finally {
      setIsScanning(false);
    }
  };

  const handleDeclareSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const res = await eventsApi.inject({
        event_type: formType,
        source_agent: formSource,
        payload: {
          location: formLocation,
          description: formDescription,
          reported_at: new Date().toISOString(),
        },
      });
      setShowDeclareModal(false);
      const rem = res.remediation_summary || res.message || 'Autonomous multi-agent remediation executed.';
      setActionNotice(`Incident logged! ${rem}`);
      await loadEvents(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionNotice(`Incident declaration failed: ${msg}`);
    } finally {
      setSubmitting(false);
    }
  };

  const RESOLVED_STATUSES = ['remediated', 'resolved', 'completed'];

  // An active exception is an event in EXCEPTION_TYPES that has NOT been remediated or completed
  const activeExceptions = events.filter((ev) =>
    EXCEPTION_TYPES.includes(ev.event_type) && !RESOLVED_STATUSES.includes(ev.status?.toLowerCase() || '')
  );

  const remediatedExceptions = events.filter((ev) =>
    EXCEPTION_TYPES.includes(ev.event_type) && RESOLVED_STATUSES.includes(ev.status?.toLowerCase() || '')
  );

  const reportingNodes = Array.from(new Set(events.map((e) => e.source_agent))).filter(Boolean);

  const filteredEvents = events.filter((ev) => {
    if (filterExceptionsOnly && !EXCEPTION_TYPES.includes(ev.event_type)) return false;
    if (selectedType !== 'all' && ev.event_type !== selectedType) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      const matchType = ev.event_type.toLowerCase().includes(q);
      const matchSource = ev.source_agent.toLowerCase().includes(q);
      const matchId = ev.event_id.toLowerCase().includes(q);
      const matchPayload = JSON.stringify(ev.payload || {}).toLowerCase().includes(q);
      return matchType || matchSource || matchId || matchPayload;
    }
    return true;
  });

  const exceptionCount = activeExceptions.length;

  useEscapeKey(showDeclareModal, () => setShowDeclareModal(false));

  return (
    <div className="page-container animate-fade-in">
      {/* Header */}
      <div className="page-header">
        <p className="page-subtitle">
          Monitor operational exceptions, logistics delays, and automated incident resolution.
        </p>
        <div className="page-actions">
          <Link
            to="/workflows?mode=events"
            className="btn-secondary"
            style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: '6px' }}
          >
            <Activity className="w-3.5 h-3.5 text-blue-500" />
            Live Event Visualizer
          </Link>
          <button
            onClick={handleAutonomousScan}
            disabled={isScanning}
            className="btn-secondary"
          >
            <Sparkles className={`w-3.5 h-3.5 text-amber-500 ${isScanning ? 'animate-spin' : ''}`} />
            {isScanning ? 'Scanning...' : 'Scan for Exceptions'}
          </button>
          <button
            onClick={() => setShowDeclareModal(true)}
            className="btn-primary"
            style={{ background: '#c81e1e' }}
          >
            <Plus className="w-4 h-4" />
            Report Incident
          </button>
        </div>
      </div>

      {actionNotice && (
        <div className="banner-info">
          <Zap className="w-4 h-4 text-blue-600 flex-shrink-0" />
          <span>{actionNotice}</span>
        </div>
      )}

      {/* Control Tower Operational Metrics */}
      <div className="stat-grid" style={{ marginBottom: '24px' }}>
        <div className="stat-card">
          <div className="stat-label">TOTAL TELEMETRY EVENTS</div>
          <div className="stat-value" style={{ color: '#0f172a' }}>
            {loading ? '—' : events.length}
          </div>
          <div className="stat-sub">Live supply chain signals</div>
        </div>

        <div
          className="stat-card"
          {...keyboardButton} onClick={() => {
            setFilterExceptionsOnly((prev) => !prev);
            if (!filterExceptionsOnly) setSelectedType('all');
          }}
          style={{
            cursor: 'pointer',
            border: filterExceptionsOnly ? '2px solid #c81e1e' : undefined,
            background: filterExceptionsOnly ? '#fef2f2' : undefined,
            transition: 'all 0.15s ease',
          }}
          title="Click to toggle filter for active exceptions"
        >
          <div className="stat-label" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>ACTIVE EXCEPTIONS</span>
            {exceptionCount > 0 && (
              <span
                style={{
                  fontSize: '10px',
                  background: filterExceptionsOnly ? '#c81e1e' : '#fee2e2',
                  color: filterExceptionsOnly ? '#ffffff' : '#c81e1e',
                  padding: '1px 6px',
                  borderRadius: '4px',
                  fontWeight: 700,
                }}
              >
                {filterExceptionsOnly ? 'Filtered' : 'Filter'}
              </span>
            )}
          </div>
          <div className="stat-value" style={{ color: exceptionCount > 0 ? '#c81e1e' : '#046c4e' }}>
            {loading ? '—' : exceptionCount}
          </div>
          <div className="stat-sub">{exceptionCount > 0 ? 'Requires attention' : 'All lanes nominal'}</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">AUTOMATED MITIGATIONS</div>
          <div className="stat-value" style={{ color: '#046c4e' }}>
            {loading ? '—' : remediatedExceptions.length}
          </div>
          <div className="stat-sub">Resolved</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">SUPERVISED NODES</div>
          <div className="stat-value" style={{ color: '#2563eb' }}>
            {loading ? '—' : reportingNodes.length}
          </div>
          <div className="stat-sub">Active sources</div>
        </div>
      </div>

      {/* Active Exceptions Under Mitigation Banner */}
      {activeExceptions.length > 0 && (
        <div
          style={{
            background: '#fffbeb',
            border: '1px solid #fde68a',
            borderRadius: 'var(--radius-lg)',
            padding: '16px 20px',
            marginBottom: '24px',
            boxShadow: '0 1px 3px rgba(0,0,0,0.03)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', flexWrap: 'wrap', gap: '8px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <AlertTriangle className="w-5 h-5 text-amber-600" />
              <h3 style={{ fontSize: '14px', fontWeight: 700, margin: 0, color: '#92400e' }}>
                Active Exceptions ({activeExceptions.length})
              </h3>
            </div>
            <button
              onClick={() => {
                setFilterExceptionsOnly((prev) => !prev);
                if (!filterExceptionsOnly) setSelectedType('all');
              }}
              className="btn-secondary"
              style={{
                fontSize: '11px',
                padding: '3px 10px',
                height: '28px',
                background: '#ffffff',
                borderColor: '#fcd34d',
                color: '#92400e',
                fontWeight: 600,
              }}
            >
              {filterExceptionsOnly ? 'Show All Telemetry Events' : 'Filter Telemetry Stream Below'}
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2-5)' }}>
            {activeExceptions.map((ex) => {
              const info = getExceptionSummary(ex);
              return (
                <div
                  key={ex.event_id}
                  style={{
                    background: 'var(--c-bg-card)',
                    border: '1px solid var(--c-warning-border)',
                    borderRadius: 'var(--radius-md)',
                    padding: 'var(--space-3) var(--space-4)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    flexWrap: 'wrap',
                    gap: 'var(--space-3)',
                  }}
                >
                  <div style={{ flex: 1, minWidth: '240px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexWrap: 'wrap' }}>
                      <span style={{ fontSize: 'var(--text-base)', fontWeight: 700, color: 'var(--c-text-primary)' }}>
                        {info.title}
                      </span>
                      <span style={{ fontSize: 'var(--text-xs)', background: 'var(--c-warning-bg)', color: 'var(--c-warning)', border: '1px solid var(--c-warning-border)', padding: '1px 8px', borderRadius: 'var(--radius-full)', fontWeight: 600 }}>
                        Source: {ex.source_agent}
                      </span>
                      <span style={{ fontSize: 'var(--text-xs)', background: 'var(--c-success-bg)', color: 'var(--c-success)', border: '1px solid var(--c-success-border)', padding: '1px 8px', borderRadius: 'var(--radius-full)', fontWeight: 600 }}>
                        Mitigation Active
                      </span>
                    </div>
                    <div style={{ fontSize: 'var(--text-sm)', color: 'var(--c-text-secondary)', marginTop: '4px' }}>
                      {info.details}
                    </div>
                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--c-text-muted)', marginTop: '2px', fontFamily: 'var(--font-mono)' }}>
                      Event ID: {ex.event_id} • Reported {formatTimeAgo(ex.timestamp)}
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    {info.linkTo && (
                      <Link
                        to={info.linkTo}
                        className="btn-secondary btn-sm"
                      >
                        <span>{info.linkText}</span>
                        <ArrowRight className="w-3 h-3" />
                      </Link>
                    )}
                    {info.secondaryLinkTo && (
                      <Link
                        to={info.secondaryLinkTo}
                        className="btn-primary btn-sm"
                      >
                        <span>{info.secondaryLinkText}</span>
                        <ArrowRight className="w-3 h-3" />
                      </Link>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Incident Stream & Telemetry Log */}
      <div className="card" style={{ padding: 'var(--space-5)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 'var(--space-4)', flexWrap: 'wrap', gap: '12px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
            <Activity className="w-4 h-4 text-emerald-600" />
            <h2 style={{ fontSize: 'var(--text-md)', fontWeight: 600, margin: 0, color: 'var(--c-text-primary)', letterSpacing: 'var(--track-snug)' }}>
              Live Telemetry & Exception Stream
            </h2>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
              <button
                onClick={() => {
                  setFilterExceptionsOnly((prev) => !prev);
                  if (!filterExceptionsOnly) setSelectedType('all');
                }}
                className={`filter-pill ${filterExceptionsOnly ? 'active' : ''}`}
                style={filterExceptionsOnly ? { background: '#c81e1e', color: '#ffffff', borderColor: '#c81e1e' } : { borderColor: activeExceptions.length > 0 ? '#fca5a5' : '#e2e8f0', color: activeExceptions.length > 0 ? '#b91c1c' : '#475569', fontWeight: 600 }}
              >
                Exceptions ({activeExceptions.length > 0 ? `${activeExceptions.length} active` : `${remediatedExceptions.length} remediated`})
              </button>
              {['all', 'DeliveryDelayed', 'InventoryLow', 'QualityAlertRaised'].map((t) => (
                <button
                  key={t}
                  onClick={() => {
                    setSelectedType(t);
                    setFilterExceptionsOnly(false);
                  }}
                  className={`filter-pill ${selectedType === t && !filterExceptionsOnly ? 'active' : ''}`}
                >
                  {t === 'all' ? 'All' : t.replace('Detected', '').replace('Raised', '')}
                </button>
              ))}
            </div>

            <div className="search-box">
              <Search className="w-3.5 h-3.5 text-slate-400" />
              <input
                type="text"
                placeholder="Search event type, sensor, ID..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="search-input"
                style={{ width: '180px' }}
              />
            </div>
          </div>
        </div>

        {/* Events Table */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {filteredEvents.map((ev) => {
            const isExpanded = expandedId === ev.event_id;
            const isException = EXCEPTION_TYPES.includes(ev.event_type);
            const info = getExceptionSummary(ev);

            return (
              <div
                key={ev.event_id}
                style={{
                  background: '#f8fafc',
                  border: isException ? '1px solid #fde68a' : '1px solid #e2e8f0',
                  borderRadius: 'var(--radius-md)',
                  padding: '14px 18px',
                  transition: 'all 0.15s ease',
                }}
              >
                <div
                  style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }}
                  {...keyboardButton} onClick={() => setExpandedId(isExpanded ? null : ev.event_id)}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    <div style={{ color: isException ? '#a34a08' : '#2563eb' }}>
                      {isException ? <AlertTriangle className="w-4 h-4" /> : <Activity className="w-4 h-4" />}
                    </div>
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <span style={{ fontWeight: 700, fontSize: '13px', color: isException ? '#92400e' : '#0f172a' }}>
                          {isException ? info.title : ev.event_type}
                        </span>
                        {isException && (
                          <span style={{ fontSize: '10px', background: '#fef3c7', color: '#a34a08', border: '1px solid #fde68a', padding: '1px 6px', borderRadius: '4px', fontWeight: 600 }}>
                            {ev.event_type}
                          </span>
                        )}
                        <span style={{ fontSize: '11px', background: '#ffffff', color: '#475569', border: '1px solid #e2e8f0', padding: '2px 8px', borderRadius: '9999px' }}>
                          Source: {ev.source_agent}
                        </span>
                      </div>
                      {isException && (
                        <div style={{ fontSize: '12px', color: '#475569', marginTop: '3px' }}>
                          {info.details}
                        </div>
                      )}
                      <div style={{ fontSize: '11px', color: '#586374', marginTop: '2px', fontFamily: 'monospace' }}>
                        ID: {ev.event_id}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
                    {isException ? (
                      RESOLVED_STATUSES.includes(ev.status?.toLowerCase() || '') ? (
                        <span style={{ fontSize: '11px', color: '#046c4e', background: '#ecfdf5', padding: '3px 10px', borderRadius: '9999px', border: '1px solid #a7f3d0', fontWeight: 600 }}>
                          Remediation Complete
                        </span>
                      ) : (
                        <span style={{ fontSize: '11px', color: '#c81e1e', background: '#fef2f2', padding: '3px 10px', borderRadius: '9999px', border: '1px solid #fecaca', fontWeight: 600 }}>
                          Mitigation In Progress
                        </span>
                      )
                    ) : (
                      <span style={{ fontSize: '11px', color: '#2563eb', background: '#eff6ff', padding: '3px 10px', borderRadius: '9999px', border: '1px solid #bfdbfe', fontWeight: 600 }}>
                        Telemetry Recorded
                      </span>
                    )}
                    <span style={{ fontSize: '11px', color: '#586374', display: 'flex', alignItems: 'center', gap: '4px' }}>
                      <Clock className="w-3 h-3 text-slate-400" />
                      {formatTimeAgo(ev.timestamp)}
                    </span>
                    {isExpanded ? <ChevronDown className="w-4 h-4 text-slate-400" /> : <ChevronRight className="w-4 h-4 text-slate-400" />}
                  </div>
                </div>

                {/* Expanded Incident Telemetry & Impact Assessment */}
                {isExpanded && (
                  <div style={{ marginTop: '14px', paddingTop: '14px', borderTop: '1px solid #e2e8f0' }}>
                    <div style={{ fontSize: '11px', color: '#475569', fontWeight: 600, marginBottom: '8px', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                      Incident Telemetry & Impact Details
                    </div>
                    <div style={{ background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 'var(--radius-md)', padding: '16px' }}>
                      <BusinessDataView
                        data={ev.payload || {}}
                        layout="grid"
                        emptyMessage="No additional telemetry recorded for this incident."
                      />
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          {filteredEvents.length === 0 && !loading && (
            <div style={{ textAlign: 'center', padding: '36px', color: '#586374' }}>
              No incidents or exceptions match current search criteria.
            </div>
          )}
        </div>
      </div>

      {/* Declare Exception Modal */}
      {showDeclareModal && (
        <div
          onClick={() => setShowDeclareModal(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.4)', backdropFilter: 'blur(2px)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 100 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{ background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 'var(--radius-lg)', padding: '24px', width: '480px', maxWidth: '90%', boxShadow: '0 20px 25px -5px rgba(0,0,0,0.1)' }}
          >
            <h2 style={{ fontSize: '18px', fontWeight: 700, margin: '0 0 8px 0', color: '#0f172a' }}>
              Declare Exception
            </h2>
            <p style={{ fontSize: '12px', color: '#586374', margin: '0 0 16px 0' }}>
              Broadcast an operational incident for automated agent remediation.
            </p>

            <form onSubmit={handleDeclareSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <label htmlFor="controltower-field-1" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Exception Category</label>
                <select id="controltower-field-1"
                  value={formType}
                  onChange={(e) => setFormType(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                >
                  <option value="DeliveryDelayed">DeliveryDelayed (Carrier Delay / Storm)</option>
                  <option value="InventoryLow">InventoryLow (Warehouse Stockout Threat)</option>
                  <option value="QualityAlertRaised">QualityAlertRaised (Component Inspection Failure)</option>
                  <option value="DemandSpikeDetected">DemandSpikeDetected (Regional Demand Surge)</option>
                </select>
              </div>

              <div>
                <label htmlFor="controltower-field-2" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Reporting Sensor / Telemetry Source</label>
                <input id="controltower-field-2"
                  type="text"
                  value={formSource}
                  onChange={(e) => setFormSource(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                />
              </div>

              <div>
                <label htmlFor="controltower-field-3" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Affected Facility / Checkpoint</label>
                <input id="controltower-field-3"
                  type="text"
                  value={formLocation}
                  onChange={(e) => setFormLocation(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                  required
                />
              </div>

              <div>
                <label htmlFor="controltower-field-4" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Incident Description & Impact</label>
                <textarea id="controltower-field-4"
                  rows={3}
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px', resize: 'vertical' }}
                  required
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '12px' }}>
                <button
                  type="button"
                  onClick={() => setShowDeclareModal(false)}
                  className="btn-secondary"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="btn-primary"
                  style={{ background: '#c81e1e' }}
                >
                  {submitting ? 'Broadcasting...' : 'Broadcast Exception'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
