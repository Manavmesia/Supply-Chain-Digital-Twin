// TypeScript interfaces for the AI Supply Chain Digital Twin API

export interface WorkflowItem {
  product_id: string;
  quantity: number;
}

export interface WorkflowRequest {
  customer_id: string;
  items: WorkflowItem[];
  delay_seconds?: number;
}

export interface WorkflowAccepted {
  workflow_id: string;
  correlation_id: string;
  status: string;
  message: string;
}

export interface BlackboardEntry {
  agent_id: string;
  timestamp: string;
  confidence: number;
  rationale: string;
  status: 'proposed' | 'contested' | 'accepted' | 'superseded' | string;
  data: Record<string, unknown>;
  message_type?: string | null;
  topic?: string | null;
}

export interface WorkflowStatus {
  workflow_id: string;
  correlation_id: string | null;
  workflow_status: string;
  current_node: string | null;
  active_agents: string[];
  order: Record<string, unknown> | null;
  customer?: Record<string, unknown> | null;
  shipment: Record<string, unknown> | null;
  executive_decision: Record<string, unknown> | null;
  supplier?: Record<string, unknown> | null;
  replenishment_requests?: Record<string, unknown>[] | null;
  requires_human_approval: boolean;
  event_count: number;
  error_count: number;
  blackboard?: Record<string, BlackboardEntry[]> | null;
  human_overrides?: Record<string, unknown> | null;
}

export interface AgentTrace {
  agent_code: string;
  agent_name: string;
  started_at: string;
  finished_at: string;
  duration_ms: number;
  status: 'completed' | 'failed';
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  decision: Record<string, unknown> | null;
  events_published: Record<string, unknown>[];
}

export interface WorkflowTrace {
  workflow_id: string;
  workflow_status: string;
  agents_executed: number;
  traces: AgentTrace[];
}

export interface WorkflowSummary {
  workflow_id: string;
  correlation_id: string;
  workflow_status: string;
  created_at: string;
  updated_at: string;
  order_id?: string;
  customer_id?: string;
  total_amount?: string;
  order_status?: string;
  requires_human_approval: boolean;
  active_agents: string[];
  event_count: number;
  error_count: number;
}

// Analytics / Dashboard
export interface DashboardKPIs {
  total_orders: number;
  total_revenue: string;
  delivered_orders: number;
  fill_rate_pct: number;
  active_suppliers: number;
  avg_supplier_reliability: number;
  low_stock_alerts: number;
  out_of_stock_alerts: number;
  total_inventory_locations?: number;
  sku_availability_pct?: number;
  total_agents: number;
}

export interface DashboardData {
  kpis: DashboardKPIs;
  orders_by_status: Record<string, number>;
  recent_orders: RecentOrder[];
  inventory_health: {
    total_locations: number;
    low_stock: number;
    out_of_stock: number;
    healthy: number;
  };
  recent_reports: RecentReport[];
}

export interface RecentOrder {
  order_id: string;
  customer_id?: string;
  customer_name?: string;
  workflow_id?: string | null;
  status: string;
  priority: string;
  total_amount: string;
  created_at: string | null;
}

export interface RecentReport {
  report_id: string;
  title: string;
  status: string;
  created_at: string | null;
}

// Orders
export interface Order {
  order_id: string;
  customer_id: string;
  customer_name?: string;
  customer?: {
    name: string | null;
    tier: string | null;
    email: string | null;
  };
  status: string;
  priority: string;
  total_amount: string;
  currency: string;
  workflow_id: string | null;
  created_at: string | null;
  items: OrderItem[];
}

export interface OrderItem {
  order_item_id: string;
  product_id: string;
  product_name?: string;
  sku?: string;
  quantity: number;
  unit_price: string;
  line_total: string;
}

export interface OrderStats {
  total_orders: number;
  total_revenue: string;
  by_status: Record<string, number>;
  by_priority: Record<string, number>;
}

// Inventory
export interface InventoryRecord {
  inventory_id: string;
  product_id: string;
  product_name: string;
  sku: string;
  warehouse_id: string;
  warehouse_name: string;
  warehouse_city: string;
  available_qty: number;
  reserved_qty: number;
  net_available: number;
  safety_stock: number;
  reorder_point: number | null;
  status: 'ok' | 'low' | 'critical';
}

export interface InventorySummary {
  total_sku_locations: number;
  total_available_units: number;
  total_reserved_units: number;
  net_available_units: number;
  low_stock_locations: number;
  out_of_stock_locations: number;
  fill_rate_pct: number;
}

export interface PurchaseOrder {
  po_id: string;
  supplier_id: string;
  supplier_name: string;
  product_id: string;
  product_name: string;
  sku: string;
  warehouse_id: string;
  warehouse_name: string;
  quantity: number;
  unit_cost: number;
  total_cost: number;
  lead_time_days: number;
  status: 'draft' | 'in_transit' | 'received';
  workflow_id: string | null;
  created_at: string;
}

// Suppliers
export interface Supplier {
  supplier_id: string;
  name: string;
  country: string;
  lead_time_days: number;
  reliability_score: number;
  rating: number | null;
  status: string;
  risk_tier: 'low' | 'medium' | 'high';
}

export interface SupplierStats {
  total_active: number;
  avg_reliability_score: number;
  min_reliability_score: number;
  max_reliability_score: number;
  risk_tier_distribution: Record<string, number>;
}

// Reports
export interface Report {
  report_id: string;
  report_type: string;
  title: string;
  status: string;
  workflow_id: string | null;
  generated_by_agent: string | null;
  created_at: string | null;
  payload_summary: Record<string, unknown> | null;
}

// Agents
export interface AgentDefinition {
  code: string;
  name: string;
  layer: 'operational' | 'business' | 'coordination';
  description: string;
}

// Simulation
export interface SimulationScenario {
  scenario_type: string;
  customer_id: string;
  items: WorkflowItem[];
  description?: string;
}

export interface SimulationAccepted {
  simulation_id: string;
  scenario_type: string;
  status: string;
  message: string;
}

export interface SimulationResult {
  simulation_id: string;
  scenario_type: string;
  status: string;
  description: string;
  agents_executed: number;
  trace: AgentTrace[];
  summary?: {
    workflow_status: string;
    order_status: string;
    total_amount: string;
    risk_score: number;
    risk_level: string;
    ceo_approved: boolean;
    approval_tier: string;
    carrier: string;
    eta: string;
    error_count: number;
    decision_count: number;
    event_count: number;
  };
  error?: string;
}

export interface EventRemediationStep {
  step: number;
  agent_code: string;
  agent_name: string;
  status: 'pending' | 'running' | 'completed' | 'failed';
  started_at: string;
  finished_at: string;
  duration_ms: number;
  action: string;
  details: string;
  downstream_event?: string | null;
}

// Events
export interface EventRecord {
  event_id: string;
  event_type: string;
  source_agent: string;
  payload: Record<string, unknown>;
  workflow_id: string | null;
  timestamp: string;
  status: string;
  subscribers?: string[];
  remediation_summary?: string;
  remediation_status?: string;
  autonomous_actions?: Array<{
    agent: string;
    action: string;
    details: string;
    timestamp: string;
  }>;
  remediation_trace?: EventRemediationStep[];
}

// Auth
export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  role: string;
  username: string;
}

// Pagination
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

// Digital Twin Spatial & Network Topology
export interface TwinNode {
  id: string;
  name: string;
  type: 'supplier' | 'plant' | 'warehouse' | 'market';
  tier?: string;
  location: string;
  coords: { x: number; y: number };
  status: 'healthy' | 'warning' | 'critical';
  reliability?: number;
  primary_products?: string;
  lead_time_days?: number;
  active_orders?: number;
  capacity?: number;
  utilization_pct?: number;
  available_units?: number;
  reserved_units?: number;
  low_stock_count?: number;
  sla_performance?: number;
  active_runs?: number;
}

export interface TwinLane {
  id: string;
  from_node: string;
  to_node: string;
  mode: 'air' | 'sea' | 'road';
  carrier: string;
  transit_days: number;
  risk_score: number;
  status: 'active' | 'congested' | 'delayed';
}

export interface TwinActiveShipment {
  id: string;
  type: 'replenishment' | 'customer_order';
  from_node: string;
  to_node: string;
  carrier: string;
  mode: 'air' | 'sea' | 'road';
  progress_pct: number;
  payload_desc: string;
  status: string;
}

export interface TwinNetworkData {
  summary: {
    total_nodes: number;
    total_lanes: number;
    active_shipments_in_flight: number;
    network_health_score: number;
    otif_delivery_projection: number;
    co2_efficiency_rating: string;
  };
  nodes: TwinNode[];
  lanes: TwinLane[];
  active_shipments: TwinActiveShipment[];
}

// ── Real Enterprise Operational Modules ──────────────────────────────────────

// Transportation Management System (TMS)
export interface Shipment {
  shipment_id: string;
  order_id?: string | null;
  warehouse_id?: string | null;
  carrier: string;
  carrier_tracking_id: string;
  route?: string | null;
  freight_mode: 'road' | 'air' | 'ocean' | 'rail';
  origin: string;
  destination: string;
  eta?: string | null;
  actual_delivery?: string | null;
  status: 'pending' | 'assigned' | 'dispatched' | 'in_transit' | 'delivered' | 'delayed' | 'failed';
  delay_reason?: string | null;
  current_location?: string | null;
  workflow_id?: string | null;
  created_at: string;
  updated_at?: string;
}

export interface ShipmentStats {
  total_shipments: number;
  in_transit: number;
  delayed: number;
  delivered: number;
  on_time_rate_pct: number;
  by_freight_mode: Record<string, number>;
}

// Supplier Relationship Management (SRM)
export interface ProcurementPO {
  po_id: string;
  supplier_id: string;
  supplier_name: string;
  product_id: string;
  product_name: string;
  sku: string;
  warehouse_id: string;
  warehouse_name: string;
  quantity: number;
  unit_cost: number;
  total_cost: number;
  lead_time_days: number;
  status: 'draft' | 'in_transit' | 'received' | 'cancelled';
  workflow_id?: string | null;
  created_at: string;
}

export interface ProcurementStats {
  total_po_count: number;
  in_transit_count: number;
  received_count: number;
  total_spend: number;
  in_transit_spend: number;
}

export interface SupplierScorecard {
  supplier_id: string;
  name: string;
  country: string;
  lead_time_days: number;
  reliability_score: number;
  rating: number;
  status: string;
  risk_tier: 'low' | 'medium' | 'high';
  open_purchase_orders: number;
}

// Order Management System (OMS)
export interface CreateOrderPayload {
  customer_id: string;
  items: Array<{
    product_id: string;
    quantity: number;
  }>;
  priority?: 'low' | 'standard' | 'high' | 'critical';
  notes?: string;
}

