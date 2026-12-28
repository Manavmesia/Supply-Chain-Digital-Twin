import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ordersApi } from '../services/api';
import type { Order, OrderStats } from '../types';
import {
  Plus,
  RefreshCw,
  Search,
  ChevronRight,
  X,
  Zap,
  Cpu,
  FileText,
  Truck,
  Activity,
} from 'lucide-react';
import { formatCurrency, CATALOG_PRODUCTS } from '../utils/formatters';
import { OrderDecisionTrail } from '../components/orders/OrderDecisionTrail';
import { useEscapeKey } from '../utils/a11y';

const STATUS_CONFIG: Record<string, { label: string; bg: string; text: string; border: string }> = {
  pending:    { label: 'Pending Approval', bg: '#fffbeb', text: '#a34a08', border: '#fde68a' },
  processing: { label: 'Processing', bg: '#eff6ff', text: '#1d4ed8', border: '#bfdbfe' },
  in_transit: { label: 'In Transit', bg: '#eff6ff', text: '#1d4ed8', border: '#bfdbfe' },
  delivered:  { label: 'Delivered', bg: '#ecfdf5', text: '#046c4e', border: '#a7f3d0' },
  cancelled:  { label: 'Cancelled', bg: '#fef2f2', text: '#c81e1e', border: '#fecaca' },
};

const PRIORITY_BADGES: Record<string, { bg: string; text: string }> = {
  critical: { bg: '#fef2f2', text: '#c81e1e' },
  high:     { bg: '#fffbeb', text: '#a34a08' },
  standard: { bg: '#f1f5f9', text: '#475569' },
  low:      { bg: '#f8fafc', text: '#586374' },
};

const BASELINE_CUSTOMERS = [
  { id: '50000000-0000-0000-0000-000000000001', name: 'Siemens Global Automations', tier: 'Enterprise' },
  { id: '50000000-0000-0000-0000-000000000002', name: 'Tesla Energy & Storage', tier: 'Enterprise' },
  { id: '50000000-0000-0000-0000-000000000003', name: 'Schneider Electric Grid', tier: 'Enterprise' },
  { id: '50000000-0000-0000-0000-000000000004', name: 'Honeywell Aerospace', tier: 'Standard' },
];


export const OrdersPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const urlOrderId = searchParams.get('order_id') || searchParams.get('id');

  const [orders, setOrders] = useState<Order[]>([]);
  const [stats, setStats] = useState<OrderStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [userDrawerTab, setUserDrawerTab] = useState<'overview' | 'decision-trail' | null>(null);

  const effectiveSelectedId = selectedOrderId === '__dismissed__' ? null : (selectedOrderId || urlOrderId || null);
  const selectedOrder = effectiveSelectedId ? (orders.find((o) => o.order_id === effectiveSelectedId) || null) : null;
  const drawerTab: 'overview' | 'decision-trail' =
    userDrawerTab ?? (searchParams.get('tab') === 'decision' ? 'decision-trail' : 'overview');
  const setDrawerTab = (tab: 'overview' | 'decision-trail') => setUserDrawerTab(tab);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [submittingOrder, setSubmittingOrder] = useState(false);

  // New order form
  const [formCustomerId, setFormCustomerId] = useState(BASELINE_CUSTOMERS[0].id);
  const [formPriority, setFormPriority] = useState<'low' | 'standard' | 'high' | 'critical'>('standard');
  const [orderItems, setOrderItems] = useState([
    { product_id: CATALOG_PRODUCTS[0].id, quantity: 10 },
  ]);

  const isMountedRef = useRef(true);

  const loadData = useCallback(async (isSilent = false) => {
    try {
      const [listRes, statRes] = await Promise.all([
        ordersApi.list({ limit: 100 }),
        ordersApi.getStats(),
      ]);
      if (isMountedRef.current) {
        setOrders(listRes.items || []);
        setStats(statRes);
      }
    } catch (err) {
      console.error('Failed to load orders:', err);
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
      ordersApi.list({ limit: 100 }),
      ordersApi.getStats(),
    ]).then(([listRes, statRes]) => {
      if (!ignore && isMountedRef.current) {
        setOrders(listRes.items || []);
        setStats(statRes);
        setLoading(false);
      }
    }).catch((err) => {
      console.error('Failed to load orders:', err);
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

  const handleCloseDrawer = () => {
    setSelectedOrderId('__dismissed__');
    setUserDrawerTab(null);
    if (searchParams.has('order_id') || searchParams.has('id') || searchParams.has('tab')) {
      const next = new URLSearchParams(searchParams);
      next.delete('order_id');
      next.delete('id');
      next.delete('tab');
      setSearchParams(next, { replace: true });
    }
  };

  const handleCreateOrderSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingOrder) return;
    const seen = new Set<string>();
    for (const it of orderItems) {
      if (seen.has(it.product_id)) {
        setActionMessage('Duplicate product selected in order line items. Please combine quantities into one row.');
        return;
      }
      seen.add(it.product_id);
    }
    setSubmittingOrder(true);
    try {
      const res = await ordersApi.create({
        customer_id: formCustomerId,
        priority: formPriority,
        items: orderItems,
      });
      setShowCreateModal(false);
      setActionMessage(`Order ${res.order_id} created successfully.`);
      await loadData(true);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setActionMessage(`Order creation failed: ${msg}`);
    } finally {
      setSubmittingOrder(false);
    }
  };

  const handleAddItemRow = () => {
    const used = new Set(orderItems.map((i) => i.product_id));
    const nextProd = CATALOG_PRODUCTS.find((p) => !used.has(p.id)) || CATALOG_PRODUCTS[0];
    setOrderItems([...orderItems, { product_id: nextProd.id, quantity: 5 }]);
  };

  const handleRemoveItemRow = (index: number) => {
    if (orderItems.length > 1) {
      setOrderItems(orderItems.filter((_, i) => i !== index));
    }
  };

  const calculateFormTotal = () => {
    return orderItems.reduce((acc, it) => {
      const prod = CATALOG_PRODUCTS.find((p) => p.id === it.product_id);
      return acc + (prod ? prod.price * it.quantity : 0);
    }, 0);
  };

  const filteredOrders = orders.filter((o) => {
    if (statusFilter !== 'all' && o.status !== statusFilter) return false;
    if (priorityFilter !== 'all' && o.priority !== priorityFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      const matchId = o.order_id.toLowerCase().includes(q);
      const matchCust = (o.customer?.name || '').toLowerCase().includes(q);
      return matchId || matchCust;
    }
    return true;
  });

  useEscapeKey(selectedOrder !== null, () => handleCloseDrawer());
  useEscapeKey(showCreateModal, () => setShowCreateModal(false));

  return (
    <div className="page-container animate-fade-in">
      {/* Header */}
      <div className="page-header">
        <p className="page-subtitle">
          Manage customer orders, priority allocations, and fulfillment execution.
        </p>
        <div className="page-actions">
          <button onClick={() => loadData()} className="btn-secondary">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button onClick={() => setShowCreateModal(true)} className="btn-primary">
            <Plus className="w-4 h-4" />
            New Order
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
          <div className="stat-label">TOTAL REVENUE</div>
          <div className="stat-value">
            {stats ? formatCurrency(parseFloat(stats.total_revenue)) : '—'}
          </div>
          <div className="stat-sub">Contracted order volume</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">TOTAL ORDERS</div>
          <div className="stat-value" style={{ color: '#2563eb' }}>
            {stats?.total_orders ?? orders.length}
          </div>
          <div className="stat-sub">Customer purchases</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">DELIVERED</div>
          <div className="stat-value" style={{ color: '#046c4e' }}>
            {stats?.by_status?.delivered ?? 0}
          </div>
          <div className="stat-sub">Fulfilled customer deliveries</div>
        </div>

        <div className="stat-card">
          <div className="stat-label">PROCESSING</div>
          <div className="stat-value" style={{ color: '#a34a08' }}>
            {((stats?.by_status?.pending || 0) + (stats?.by_status?.in_transit || 0))}
          </div>
          <div className="stat-sub">Active in pipeline</div>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="filter-toolbar">
        <div className="filter-group">
          <span className="filter-label">Status:</span>
          {['all', 'pending', 'in_transit', 'delivered'].map((st) => (
            <button
              key={st}
              onClick={() => setStatusFilter(st)}
              className={`filter-pill ${statusFilter === st ? 'active' : ''}`}
            >
              {st === 'all' ? 'All' : st.replace('_', ' ')}
            </button>
          ))}
          <span style={{ margin: '0 4px', color: '#cbd5e1' }}>|</span>
          <span className="filter-label">Priority:</span>
          {['all', 'high', 'standard', 'critical'].map((pr) => (
            <button
              key={pr}
              onClick={() => setPriorityFilter(pr)}
              className={`filter-pill ${priorityFilter === pr ? 'active' : ''}`}
            >
              {pr}
            </button>
          ))}
        </div>

        <div className="search-box">
          <Search className="w-3.5 h-3.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search order ID or customer..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="search-input"
          />
        </div>
      </div>

      {/* Orders Table */}
      <div className="table-wrapper">
        <table>
          <thead>
            <tr>
              <th>ORDER ID</th>
              <th>CUSTOMER</th>
              <th>PRIORITY</th>
              <th>ORDER VALUE</th>
              <th>STATUS</th>
              <th>DECISION AUDIT</th>
              <th style={{ textAlign: 'right' }}>ACTION</th>
            </tr>
          </thead>
          <tbody>
            {filteredOrders.map((ord) => {
              const badge = STATUS_CONFIG[ord.status] || STATUS_CONFIG.pending;
              const priBadge = PRIORITY_BADGES[ord.priority] || PRIORITY_BADGES.standard;

              return (
                <tr
                  key={ord.order_id}
                  style={{ cursor: 'pointer' }}
                  onClick={() => {
                    setSelectedOrderId(ord.order_id);
                    setDrawerTab('overview');
                  }}
                >
                  <td style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--c-text-primary)' }}>
                    {ord.order_id.slice(0, 16)}...
                  </td>
                  <td>
                    <div style={{ color: 'var(--c-text-primary)', fontWeight: 500 }}>
                      {ord.customer?.name || ord.customer_name || 'Enterprise Client'}
                    </div>
                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--c-text-muted)' }}>
                      {ord.customer?.email || 'contact@client.com'}
                    </div>
                  </td>
                  <td>
                    <span
                      style={{
                        fontSize: 'var(--text-xs)',
                        fontWeight: 600,
                        padding: '3px 8px',
                        borderRadius: 'var(--radius-full)',
                        background: priBadge.bg,
                        color: priBadge.text,
                        textTransform: 'uppercase',
                        letterSpacing: 'var(--track-wide)',
                      }}
                    >
                      {ord.priority}
                    </span>
                  </td>
                  <td style={{ fontWeight: 600, color: 'var(--c-success)', fontFamily: 'var(--font-mono)' }}>
                    {formatCurrency(parseFloat(ord.total_amount))}
                  </td>
                  <td>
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
                  </td>
                  <td style={{ padding: '14px 16px' }}>
                    {ord.workflow_id ? (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedOrderId(ord.order_id);
                          setDrawerTab('decision-trail');
                        }}
                        title="Decision Audit"
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '6px',
                          color: '#4338ca',
                          background: '#eef2ff',
                          border: '1px solid #c7d2fe',
                          borderRadius: '6px',
                          padding: '4px 9px',
                          fontSize: '11px',
                          fontWeight: 600,
                          cursor: 'pointer',
                          transition: 'all 0.15s ease',
                        }}
                      >
                        <Cpu className="w-3.5 h-3.5 text-indigo-600" />
                        <span>Audit</span>
                      </button>
                    ) : (
                      <span style={{ color: '#64748b', fontSize: '11px', fontStyle: 'italic' }}>Direct</span>
                    )}
                  </td>
                  <td style={{ padding: '14px 16px', textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', justifyContent: 'flex-end' }}>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedOrderId(ord.order_id);
                          setDrawerTab('overview');
                        }}
                        title="Order Details"
                        style={{
                          background: '#ffffff',
                          border: '1px solid #cbd5e1',
                          color: '#0f172a',
                          borderRadius: '6px',
                          padding: '4px 9px',
                          cursor: 'pointer',
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '4px',
                          fontSize: '11px',
                          fontWeight: 600,
                          boxShadow: '0 1px 2px rgba(0,0,0,0.03)',
                        }}
                      >
                        <FileText className="w-3.5 h-3.5 text-slate-500" />
                        <span>Details</span>
                      </button>
                      <Link
                        to={`/shipments?search=${ord.order_id}`}
                        onClick={(e) => e.stopPropagation()}
                        title="Track Shipment"
                        style={{
                          background: '#eff6ff',
                          border: '1px solid #bfdbfe',
                          color: '#1d4ed8',
                          borderRadius: '6px',
                          padding: '4px 7px',
                          display: 'inline-flex',
                          alignItems: 'center',
                          textDecoration: 'none',
                          fontSize: '11px',
                        }}
                      >
                        <Truck className="w-3.5 h-3.5" />
                      </Link>
                    </div>
                  </td>
                </tr>
              );
            })}

            {filteredOrders.length === 0 && (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', padding: '36px', color: '#586374' }}>
                  No commercial orders found matching filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Order Detail Drawer */}
      {selectedOrder && (
        <div
          onClick={handleCloseDrawer}
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.4)', backdropFilter: 'blur(2px)', display: 'flex', justifyContent: 'flex-end', zIndex: 110 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{ width: '600px', maxWidth: '100%', background: '#ffffff', height: '100%', padding: '24px', borderLeft: '1px solid #e2e8f0', boxShadow: '-4px 0 24px rgba(0,0,0,0.08)', overflowY: 'auto' }}
          >
            {/* Header */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <h2 style={{ fontSize: '18px', fontWeight: 700, margin: 0, color: '#0f172a' }}>
                    Order Details
                  </h2>
                  <span
                    style={{
                      fontSize: 'var(--text-xs)',
                      fontWeight: 600,
                      padding: '2px 8px',
                      borderRadius: 'var(--radius-full)',
                      background: (STATUS_CONFIG[selectedOrder.status] || STATUS_CONFIG.pending).bg,
                      color: (STATUS_CONFIG[selectedOrder.status] || STATUS_CONFIG.pending).text,
                      border: `1px solid ${(STATUS_CONFIG[selectedOrder.status] || STATUS_CONFIG.pending).border}`,
                    }}
                  >
                    {(STATUS_CONFIG[selectedOrder.status] || STATUS_CONFIG.pending).label}
                  </span>
                </div>
                <div style={{ fontSize: '12px', fontFamily: 'monospace', color: '#586374', marginTop: '2px' }}>
                  {selectedOrder.order_id}
                </div>
              </div>
              <button
                aria-label="Close" onClick={handleCloseDrawer}
                style={{ background: 'transparent', border: 'none', color: '#586374', cursor: 'pointer' }}
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Tab selector */}
            <div style={{ display: 'flex', gap: '8px', borderBottom: '1px solid #e2e8f0', paddingBottom: '10px', marginBottom: '20px' }}>
              <button
                onClick={() => setDrawerTab('overview')}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '6px 12px',
                  fontSize: '12px',
                  fontWeight: drawerTab === 'overview' ? 600 : 500,
                  color: drawerTab === 'overview' ? '#2563eb' : '#586374',
                  background: drawerTab === 'overview' ? '#eff6ff' : 'transparent',
                  border: drawerTab === 'overview' ? '1px solid #bfdbfe' : '1px solid transparent',
                  borderRadius: '6px',
                  cursor: 'pointer',
                }}
              >
                <FileText className="w-3.5 h-3.5" />
                <span>Overview</span>
              </button>

              <button
                onClick={() => setDrawerTab('decision-trail')}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '6px 12px',
                  fontSize: '12px',
                  fontWeight: drawerTab === 'decision-trail' ? 600 : 500,
                  color: drawerTab === 'decision-trail' ? '#2563eb' : '#586374',
                  background: drawerTab === 'decision-trail' ? '#eff6ff' : 'transparent',
                  border: drawerTab === 'decision-trail' ? '1px solid #bfdbfe' : '1px solid transparent',
                  borderRadius: '6px',
                  cursor: 'pointer',
                }}
              >
                <Cpu className="w-3.5 h-3.5" />
                <span>Decision Trail</span>
                {selectedOrder.workflow_id && (
                  <span style={{ fontSize: '10px', background: '#dbeafe', color: '#1d4ed8', padding: '1px 5px', borderRadius: '4px', fontWeight: 700 }}>
                    Active
                  </span>
                )}
              </button>
            </div>

            {drawerTab === 'overview' ? (
              <div>
                <div style={{ background: '#f8fafc', borderRadius: '8px', padding: '16px', marginBottom: '20px', border: '1px solid #e2e8f0' }}>
                  <div style={{ fontSize: '11px', color: '#586374', textTransform: 'uppercase', fontWeight: 600, marginBottom: '8px' }}>
                    Customer Account
                  </div>
                  <div style={{ fontSize: '15px', fontWeight: 600, color: '#0f172a' }}>
                    {selectedOrder.customer?.name || selectedOrder.customer_name || 'Enterprise Customer'}
                  </div>
                  <div style={{ fontSize: '12px', color: '#586374', marginTop: '2px' }}>
                    {selectedOrder.customer?.email || 'procurement@client.com'}
                  </div>
                </div>

                <div style={{ marginBottom: '20px' }}>
                  <div style={{ fontSize: '12px', color: '#586374', fontWeight: 600, textTransform: 'uppercase', marginBottom: '10px' }}>
                    Line Items ({selectedOrder.items?.length || 1})
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    {(selectedOrder.items || []).map((item, idx) => (
                      <div
                        key={item.order_item_id || idx}
                        style={{
                          background: '#f8fafc',
                          border: '1px solid #e2e8f0',
                          borderRadius: '6px',
                          padding: '12px',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 600, color: '#0f172a', fontSize: '13px' }}>
                            {item.product_name || 'Industrial System Component'}
                          </div>
                          <div style={{ fontSize: '11px', color: '#586374' }}>
                            {item.sku || 'SKU-001'} &bull; Qty: {item.quantity}
                          </div>
                        </div>
                        <div style={{ textAlign: 'right' }}>
                          <div style={{ fontWeight: 600, color: '#046c4e', fontSize: '13px' }}>
                            {formatCurrency(parseFloat(item.line_total || '0'))}
                          </div>
                          <div style={{ fontSize: '11px', color: '#586374' }}>
                            @{formatCurrency(parseFloat(item.unit_price || '0'))}/unit
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div style={{ background: '#f8fafc', borderRadius: 'var(--radius-md)', padding: '16px', border: '1px solid #e2e8f0', marginBottom: '24px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ color: '#586374', fontSize: '13px' }}>Total Commercial Value:</span>
                    <span style={{ fontSize: '18px', fontWeight: 700, color: '#046c4e' }}>
                      {formatCurrency(parseFloat(selectedOrder.total_amount))}
                    </span>
                  </div>
                </div>

                {selectedOrder.workflow_id ? (
                  <button
                    onClick={() => setDrawerTab('decision-trail')}
                    className="btn-primary"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '8px',
                      width: '100%',
                      padding: '12px',
                      cursor: 'pointer',
                      borderRadius: '6px',
                      border: 'none',
                    }}
                  >
                    <Cpu className="w-4 h-4" />
                    <span>View Multi-Agent Decision & Audit Trail</span>
                    <ChevronRight className="w-4 h-4" />
                  </button>
                ) : (
                  <div style={{ textAlign: 'center', color: '#586374', fontSize: '12px', padding: '12px' }}>
                    No automated decision audit trail attached to this manual transaction.
                  </div>
                )}
              </div>
            ) : (
              <div>
                {selectedOrder.workflow_id ? (
                  <div>
                    <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '12px' }}>
                      <Link
                        to={`/workflows?workflow_id=${selectedOrder.workflow_id}`}
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '6px',
                          padding: '6px 12px',
                          borderRadius: '6px',
                          fontSize: '12px',
                          fontWeight: 600,
                          background: 'rgba(37,99,235,0.08)',
                          color: '#2563eb',
                          border: '1px solid rgba(37,99,235,0.25)',
                          textDecoration: 'none',
                        }}
                      >
                        <Activity size={13} />
                        <span>View in Live Visualizer</span>
                      </Link>
                    </div>
                    <OrderDecisionTrail
                      workflowId={selectedOrder.workflow_id}
                      orderId={selectedOrder.order_id}
                      onRefresh={loadData}
                    />
                  </div>
                ) : (
                  <div style={{ padding: '36px 16px', textAlign: 'center', color: '#586374', fontSize: '13px' }}>
                    No multi-agent execution pipeline recorded for this direct order.
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Create Order Modal */}
      {showCreateModal && (
        <div
          onClick={() => setShowCreateModal(false)}
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.4)', backdropFilter: 'blur(2px)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 100 }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{ background: '#ffffff', border: '1px solid #e2e8f0', borderRadius: 'var(--radius-lg)', padding: '24px', width: '560px', maxWidth: '90%', maxHeight: '90vh', overflowY: 'auto', boxShadow: '0 20px 25px -5px rgba(0,0,0,0.1)' }}
          >
            <h2 style={{ fontSize: '18px', fontWeight: 700, margin: '0 0 16px 0', color: '#0f172a' }}>
              Create Order
            </h2>
            <form onSubmit={handleCreateOrderSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <label htmlFor="orders-field-1" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Customer Client</label>
                <select id="orders-field-1"
                  value={formCustomerId}
                  onChange={(e) => setFormCustomerId(e.target.value)}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                >
                  {BASELINE_CUSTOMERS.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.tier})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="orders-field-2" style={{ display: 'block', fontSize: '12px', color: '#475569', marginBottom: '4px', fontWeight: 500 }}>Priority Level</label>
                <select id="orders-field-2"
                  value={formPriority}
                  onChange={(e) => setFormPriority(e.target.value as 'low' | 'standard' | 'high' | 'critical')}
                  style={{ width: '100%', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '13px' }}
                >
                  <option value="standard">Standard Priority</option>
                  <option value="high">High Priority</option>
                  <option value="critical">Critical (Expedited)</option>
                  <option value="low">Low Priority</option>
                </select>
              </div>

              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                  <label htmlFor="orders-field-3" style={{ fontSize: '12px', color: '#475569', fontWeight: 500 }}>Order Line Items</label>
                  <button
                    type="button"
                    onClick={handleAddItemRow}
                    style={{ background: 'transparent', border: 'none', color: '#2563eb', fontSize: '12px', cursor: 'pointer', fontWeight: 600 }}
                  >
                    + Add Product
                  </button>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {orderItems.map((item, idx) => (
                    <div key={idx} style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                      <select id="orders-field-3"
                        aria-label="Product" value={item.product_id}
                        onChange={(e) => {
                          const newItems = [...orderItems];
                          newItems[idx].product_id = e.target.value;
                          setOrderItems(newItems);
                        }}
                        style={{ flex: 1, padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '12px' }}
                      >
                        {CATALOG_PRODUCTS.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name} ({p.sku}) - ${p.price}
                          </option>
                        ))}
                      </select>
                      <input
                        type="number"
                        min="1"
                        aria-label="Quantity" value={item.quantity}
                        onChange={(e) => {
                          const newItems = [...orderItems];
                          newItems[idx].quantity = Math.max(1, parseInt(e.target.value) || 1);
                          setOrderItems(newItems);
                        }}
                        style={{ width: '80px', padding: '8px 12px', background: '#ffffff', border: '1px solid #cbd5e1', borderRadius: 'var(--radius-md)', color: '#0f172a', fontSize: '12px' }}
                      />
                      {orderItems.length > 1 && (
                        <button
                          type="button"
                          aria-label="Remove item" onClick={() => handleRemoveItemRow(idx)}
                          style={{ background: 'transparent', border: 'none', color: '#c81e1e', cursor: 'pointer', padding: '4px' }}
                        >
                          <X className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div style={{ background: '#f8fafc', padding: '12px 16px', borderRadius: 'var(--radius-md)', border: '1px solid #e2e8f0', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '12px', color: '#475569' }}>Calculated Total:</span>
                <span style={{ fontSize: '16px', fontWeight: 700, color: '#046c4e' }}>
                  {formatCurrency(calculateFormTotal())}
                </span>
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
                  disabled={submittingOrder}
                  className="btn-primary"
                >
                  {submittingOrder ? 'Submitting...' : 'Submit Commercial Order'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
