import React, { useEffect, useState, useCallback, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { shipmentsApi } from '../services/api';
import type { Shipment, ShipmentStats } from '../types';
import {
  Truck,
  Plane,
  Ship,
  Train,
  AlertTriangle,
  Clock,
  ArrowRight,
  Search,
  RefreshCw,
  Plus,
  Navigation,
  Zap,
} from 'lucide-react';
import { useEscapeKey } from '../utils/a11y';

const MODE_ICONS: Record<string, React.ReactNode> = {
  road: <Truck className="w-4 h-4 text-slate-600" />,
  air: <Plane className="w-4 h-4 text-slate-600" />,
  ocean: <Ship className="w-4 h-4 text-slate-600" />,
  rail: <Train className="w-4 h-4 text-slate-600" />,
};

const STATUS_BADGES: Record<string, { label: string; bg: string; text: string; border: string }> = {
  in_transit: { label: 'In Transit', bg: '#eff6ff', text: '#2563eb', border: '#bfdbfe' },
  delivered: { label: 'Delivered', bg: '#ecfdf5', text: '#046c4e', border: '#a7f3d0' },
  delayed: { label: 'Delayed', bg: '#fef2f2', text: '#c81e1e', border: '#fecaca' },
  pending: { label: 'Pending', bg: '#f8fafc', text: '#586374', border: '#e2e8f0' },
};

export const ShipmentsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [stats, setStats] = useState<ShipmentStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState(() => searchParams.get('search') || '');
  const [modeFilter, setModeFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [reroutingId, setReroutingId] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showStatusModal, setShowStatusModal] = useState<Shipment | null>(null);
  const [submittingCreate, setSubmittingCreate] = useState(false);
  const [submittingStatus, setSubmittingStatus] = useState(false);

  // Form states
  const [newOrigin, setNewOrigin] = useState('Newark Distribution Center');
  const [newDestination, setNewDestination] = useState('Frankfurt Logistics Centre');
  const [newCarrier, setNewCarrier] = useState('Global Intermodal Logistics');
  const [newMode, setNewMode] = useState<'road' | 'air' | 'ocean' | 'rail'>('road');

  // Status modal form
  const [updateStatusVal, setUpdateStatusVal] = useState<Shipment['status']>('in_transit');
  const [updateLocationVal, setUpdateLocationVal] = useState('');
  const [updateReasonVal, setUpdateReasonVal] = useState('');

  const isMountedRef = useRef(true);

  const loadData = useCallback(async (isSilent = false) => {
    try {
      const [listRes, statsRes] = await Promise.all([
        shipmentsApi.list({ limit: 100 }),
        shipmentsApi.getStats(),
      ]);
      if (isMountedRef.current) {
        setShipments(listRes.items || []);
        setStats(statsRes);
        setShowStatusModal((prev) => {
          if (!prev) return null;
          const updated = (listRes.items || []).find((s: Shipment) => s.shipment_id === prev.shipment_id);
          return updated || prev;
        });
      }
    } catch (err) {
      console.error('Failed to load shipments:', err);
    } finally {
      if (isMountedRef.current && !isSilent) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    let ignore = false;
    isMountedRef.current = true;
    Promise.all([
      shipmentsApi.list({ limit: 100 }),
      shipmentsApi.getStats(),
    ]).then(([listRes, statsRes]) => {
      if (!ignore && isMountedRef.current) {
        setShipments(listRes.items || []);
        setStats(statsRes);
        setLoading(false);
      }
    }).catch((err) => {
      console.error('Failed to load shipments:', err);
      if (!ignore && isMountedRef.current) setLoading(false);
    });
    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') {
        void loadData(true);
      }
    }, 3500);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void loadData(true);
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      ignore = true;
      isMountedRef.current = false;
      clearInterval(interval);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [loadData]);

  const handleRerouteAir = async (shipment: Shipment) => {
    setReroutingId(shipment.shipment_id);
    setActionMessage(null);
    try {
      await shipmentsApi.reroute(shipment.shipment_id, {
        new_freight_mode: 'air',
        new_carrier: 'FedEx Priority Air Cargo',
        reason: 'Autonomous ADS-06 bottleneck resolution — shifted from bottlenecked corridor to express air bridge.',
      });
      setActionMessage(`Shipment ${shipment.carrier_tracking_id} successfully rerouted to Express Air Cargo!`);
      await loadData(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionMessage(`Reroute failed: ${msg}`);
    } finally {
      setReroutingId(null);
    }
  };

  const handleCreateShipment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingCreate) return;
    const originTrim = newOrigin.trim();
    const destTrim = newDestination.trim();
    const carrierTrim = newCarrier.trim();
    if (!originTrim || !destTrim || !carrierTrim) {
      setActionMessage('Origin, destination, and carrier must not be empty.');
      return;
    }
    setSubmittingCreate(true);
    try {
      await shipmentsApi.create({
        origin: originTrim,
        destination: destTrim,
        carrier: carrierTrim,
        freight_mode: newMode,
      });
      setShowCreateModal(false);
      setActionMessage('New freight dispatch created successfully!');
      await loadData(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionMessage(`Creation failed: ${msg}`);
    } finally {
      setSubmittingCreate(false);
    }
  };

  const handleUpdateStatusSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!showStatusModal || submittingStatus) return;
    setSubmittingStatus(true);
    try {
      await shipmentsApi.updateStatus(showStatusModal.shipment_id, {
        status: updateStatusVal,
        current_location: updateLocationVal.trim() || undefined,
        delay_reason: updateReasonVal.trim() || undefined,
      });
      setShowStatusModal(null);
      setActionMessage(`Shipment ${showStatusModal.carrier_tracking_id} waypoint updated.`);
      await loadData(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionMessage(`Update failed: ${msg}`);
    } finally {
      setSubmittingStatus(false);
    }
  };

  const filtered = shipments.filter((s) => {
    if (modeFilter !== 'all' && s.freight_mode !== modeFilter) return false;
    if (statusFilter !== 'all' && s.status !== statusFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      const matchTrack = s.carrier_tracking_id?.toLowerCase().includes(q);
      const matchCarrier = s.carrier?.toLowerCase().includes(q);
      const matchOrigin = s.origin?.toLowerCase().includes(q);
      const matchDest = s.destination?.toLowerCase().includes(q);
      const matchId = s.shipment_id?.toLowerCase().includes(q);
      const matchOrder = s.order_id?.toLowerCase().includes(q);
      return matchTrack || matchCarrier || matchOrigin || matchDest || matchId || matchOrder;
    }
    return true;
  });

  useEscapeKey(showCreateModal, () => setShowCreateModal(false));
  useEscapeKey(showStatusModal !== null, () => setShowStatusModal(null));

  return (
    <div className="page-container animate-fade-in">
      {/* Header */}
      <div className="page-header">
        <p className="page-subtitle">
          Multi-modal freight tracking, transit status, and carrier waypoint monitoring.
        </p>
        <div className="page-actions">
          <button onClick={() => loadData()} className="btn-secondary">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button onClick={() => setShowCreateModal(true)} className="btn-primary">
            <Plus className="w-4 h-4" />
            Dispatch Shipment
          </button>
        </div>
      </div>

      {actionMessage && (
        <div className="banner-info">
          <Zap className="w-4 h-4 text-blue-600" />
          <span>{actionMessage}</span>
        </div>
      )}

      {/* KPI Cards */}
      <div className="stat-grid">
        <div className="stat-card">
          <div className="stat-label">TOTAL SHIPMENTS</div>
          <div className="stat-value">{stats?.total_shipments ?? shipments.length}</div>
          <div className="stat-sub">Road, air, ocean & rail</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">IN TRANSIT</div>
          <div className="stat-value" style={{ color: '#2563eb' }}>{stats?.in_transit ?? 0}</div>
          <div className="stat-sub">En route to destination</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">DELIVERED</div>
          <div className="stat-value" style={{ color: '#046c4e' }}>{stats?.delivered ?? 0}</div>
          <div className="stat-sub">Arrival confirmed</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">DELAYED</div>
          <div className="stat-value" style={{ color: '#c81e1e' }}>{stats?.delayed ?? 0}</div>
          <div className="stat-sub">Weather & transit exceptions</div>
        </div>
      </div>

      {/* Filters and Search Bar */}
      <div className="filter-toolbar">
        <div className="filter-group">
          <span className="filter-label">Mode:</span>
          {['all', 'road', 'air', 'ocean'].map((m) => (
            <button
              key={m}
              onClick={() => setModeFilter(m)}
              className={`filter-pill ${modeFilter === m ? 'active' : ''}`}
            >
              {m}
            </button>
          ))}
          <span style={{ margin: '0 4px', color: '#e2e8f0' }}>|</span>
          <span className="filter-label">Status:</span>
          {['all', 'in_transit', 'delayed', 'delivered'].map((st) => (
            <button
              key={st}
              onClick={() => setStatusFilter(st)}
              className={`filter-pill ${statusFilter === st ? 'active' : ''}`}
            >
              {st === 'all' ? 'All' : st.replace('_', ' ')}
            </button>
          ))}
        </div>

        <div className="search-box">
          <Search className="w-3.5 h-3.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search tracking, carrier, origin..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="search-input"
          />
        </div>
      </div>

      {/* Shipments Table / Cards */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
        {filtered.map((shipment) => {
          const badge = STATUS_BADGES[shipment.status] || STATUS_BADGES.in_transit;
          const isDelayed = shipment.status === 'delayed';

          return (
            <div
              key={shipment.shipment_id}
              style={{
                background: 'var(--c-bg-card)',
                border: isDelayed ? '1px solid var(--c-danger-border)' : '1px solid var(--c-border)',
                borderRadius: 'var(--radius-lg)',
                padding: 'var(--space-5) var(--space-6)',
                boxShadow: isDelayed ? '0 2px 8px rgba(225, 29, 72, 0.08)' : 'var(--shadow-card)',
                transition: 'all 0.15s ease',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 'var(--space-3)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
                  <div style={{ padding: '8px', background: 'var(--c-bg-subtle)', borderRadius: 'var(--radius-md)', border: '1px solid var(--c-border)' }}>
                    {MODE_ICONS[shipment.freight_mode] || <Truck className="w-4 h-4 text-slate-600" />}
                  </div>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 'var(--text-base)', color: 'var(--c-text-primary)' }}>
                        {shipment.carrier_tracking_id}
                      </span>
                      <span
                        style={{
                          fontSize: 'var(--text-xs)',
                          fontWeight: 600,
                          padding: '3px 10px',
                          borderRadius: 'var(--radius-full)',
                          background: badge.bg,
                          color: badge.text,
                          border: `1px solid ${badge.border}`,
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '4px',
                        }}
                      >
                        <span style={{ width: 6, height: 6, borderRadius: '50%', background: badge.text }} />
                        {badge.label}
                      </span>
                    </div>
                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--c-text-muted)', marginTop: '2px' }}>
                      Carrier: <strong style={{ color: 'var(--c-text-primary)' }}>{shipment.carrier}</strong> &bull; Freight:{' '}
                      <span style={{ textTransform: 'uppercase', color: 'var(--c-brand-accent)', fontWeight: 600 }}>{shipment.freight_mode}</span>
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  {isDelayed && (
                    <button
                      onClick={() => handleRerouteAir(shipment)}
                      disabled={reroutingId === shipment.shipment_id}
                      className="btn-primary btn-sm"
                    >
                      <Zap className="w-3.5 h-3.5 text-white" />
                      {reroutingId === shipment.shipment_id ? 'Rerouting...' : 'Reroute to Air'}
                    </button>
                  )}
                  <button
                    onClick={() => {
                      setShowStatusModal(shipment);
                      setUpdateStatusVal(shipment.status);
                      setUpdateLocationVal(shipment.current_location || '');
                      setUpdateReasonVal(shipment.delay_reason || '');
                    }}
                    className="btn-secondary btn-sm"
                  >
                    Update Status
                  </button>
                </div>
              </div>

              {/* Corridor Route Visualizer */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  background: 'var(--c-bg-subtle)',
                  padding: '12px 16px',
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--c-border)',
                  fontSize: 'var(--text-xs)',
                  gap: '12px',
                }}
              >
                <div style={{ color: '#0f172a', fontWeight: 600 }}>{shipment.origin}</div>
                <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
                <div style={{ color: '#0f172a', fontWeight: 600 }}>{shipment.destination}</div>
                <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: '8px', color: '#586374' }}>
                  <Navigation className="w-3.5 h-3.5 text-blue-600" />
                  <span>
                    Current Location: <strong style={{ color: '#0f172a' }}>{shipment.current_location || 'En Route'}</strong>
                  </span>
                  <span style={{ color: '#cbd5e1' }}>|</span>
                  <Clock className="w-3.5 h-3.5 text-slate-400" />
                  <span>ETA: {shipment.eta ? new Date(shipment.eta).toLocaleDateString() : 'Pending'}</span>
                </div>
              </div>

              {/* Disruption Alert Notice */}
              {isDelayed && shipment.delay_reason && (
                <div
                  style={{
                    marginTop: '12px',
                    padding: '10px 14px',
                    borderRadius: 'var(--radius-md)',
                    background: '#fef2f2',
                    border: '1px solid #fecaca',
                    color: '#b91c1c',
                    fontSize: '12px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '8px',
                  }}
                >
                  <AlertTriangle className="w-3.5 h-3.5 text-red-600 flex-shrink-0" />
                  <span>
                    <strong>Bottleneck Exception:</strong> {shipment.delay_reason}
                  </span>
                </div>
              )}
            </div>
          );
        })}

        {filtered.length === 0 && !loading && (
          <div style={{ textAlign: 'center', padding: '48px', color: '#586374', background: '#ffffff', borderRadius: 'var(--radius-lg)', border: '1px solid #e2e8f0' }}>
            No shipments match the current filters.
          </div>
        )}
      </div>

      {/* Dispatch Modal */}
      {showCreateModal && (
        <div
          onClick={() => setShowCreateModal(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.4)', backdropFilter: 'blur(2px)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 100 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{ background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 'var(--radius-lg)', padding: '24px', width: '480px', maxWidth: '90%', boxShadow: '0 20px 25px -5px rgba(0,0,0,0.1)' }}
          >
            <h2 style={{ fontSize: '18px', fontWeight: 700, margin: '0 0 16px 0', color: '#0f172a' }}>Dispatch Shipment</h2>
            <form onSubmit={handleCreateShipment} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <label htmlFor="shipments-field-1" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Origin Hub</label>
                <input id="shipments-field-1"
                  type="text"
                  value={newOrigin}
                  onChange={(e) => setNewOrigin(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                  required
                />
              </div>
              <div>
                <label htmlFor="shipments-field-2" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Destination Facility</label>
                <input id="shipments-field-2"
                  type="text"
                  value={newDestination}
                  onChange={(e) => setNewDestination(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                  required
                />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                <div>
                  <label htmlFor="shipments-field-3" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Carrier</label>
                  <select id="shipments-field-3"
                    value={newCarrier}
                    onChange={(e) => setNewCarrier(e.target.value)}
                    style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                  >
                    <option value="Global Intermodal Logistics">Global Intermodal Logistics</option>
                    <option value="DHL Air Express">DHL Air Express</option>
                    <option value="Maersk Line Ocean Logistics">Maersk Line Ocean Logistics</option>
                    <option value="FedEx Freight Intermodal">FedEx Freight Intermodal</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="shipments-field-4" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Freight Mode</label>
                  <select id="shipments-field-4"
                    value={newMode}
                    onChange={(e) => setNewMode(e.target.value as 'road' | 'air' | 'ocean' | 'rail')}
                    style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                  >
                    <option value="road">Road</option>
                    <option value="air">Air</option>
                    <option value="ocean">Ocean</option>
                    <option value="rail">Rail</option>
                  </select>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '12px' }}>
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="btn-secondary"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingCreate}
                  className="btn-primary"
                >
                  {submittingCreate ? 'Dispatching...' : 'Dispatch'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Update Waypoint Modal */}
      {showStatusModal && (
        <div
          onClick={() => setShowStatusModal(null)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.4)', backdropFilter: 'blur(2px)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 100 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{ background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 'var(--radius-lg)', padding: '24px', width: '460px', maxWidth: '90%', boxShadow: '0 20px 25px -5px rgba(0,0,0,0.1)' }}
          >
            <h2 style={{ fontSize: '18px', fontWeight: 700, margin: '0 0 8px 0', color: '#0f172a' }}>
              Update Status: {showStatusModal.carrier_tracking_id}
            </h2>
            <p style={{ fontSize: '12px', color: '#586374', margin: '0 0 16px 0' }}>
              Record checkpoint location or report exception.
            </p>
            <form onSubmit={handleUpdateStatusSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <label htmlFor="shipments-field-5" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Status</label>
                <select id="shipments-field-5"
                  value={updateStatusVal}
                  onChange={(e) => setUpdateStatusVal(e.target.value as 'in_transit' | 'delivered' | 'delayed' | 'pending')}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                >
                  <option value="in_transit">In Transit</option>
                  <option value="delivered">Delivered</option>
                  <option value="delayed">Delayed (Exception)</option>
                  <option value="pending">Pending</option>
                </select>
              </div>
              <div>
                <label htmlFor="shipments-field-6" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Current Location / Checkpoint</label>
                <input id="shipments-field-6"
                  type="text"
                  value={updateLocationVal}
                  onChange={(e) => setUpdateLocationVal(e.target.value)}
                  placeholder="e.g. Chicago Intermodal Yard, Gate 4"
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                />
              </div>
              {updateStatusVal === 'delayed' && (
                <div>
                  <label htmlFor="shipments-field-7" style={{ display: 'block', fontSize: '12px', color: '#c81e1e', marginBottom: '4px', fontWeight: 500 }}>Delay / Bottleneck Reason</label>
                  <input id="shipments-field-7"
                    type="text"
                    value={updateReasonVal}
                    onChange={(e) => setUpdateReasonVal(e.target.value)}
                    placeholder="e.g. Severe storm causing maritime port suspension"
                    style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #fca5a5', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                    required
                  />
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '12px' }}>
                <button
                  type="button"
                  onClick={() => setShowStatusModal(null)}
                  className="btn-secondary"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingStatus}
                  className="btn-primary"
                >
                  {submittingStatus ? 'Saving...' : 'Save Waypoint'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
