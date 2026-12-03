import type { ReactNode } from 'react';
import { ArrowRight, Box, Heart, Receipt, ShoppingBag, Users, Warehouse } from 'lucide-react';
import { completedStatuses, dropoffLocations, formatAED, saleLocations } from './inventory';
import './overview.css';

type Item = { donation_id: string; status: string; category: string; listed_online: boolean; details?: { piece_count?: number; weight_kg?: number } };
type Donation = { id: string; status: string; anonymous?: boolean; donor_id?: string | null; dropoff_location?: string | null; package_count?: number; inbound_kg?: number | null; item_count?: number | null; route_weights_kg?: Record<string, number> | null };
type Person = { archived?: boolean; contact_preference?: string };
type Cause = { id: string; name: string; archived?: boolean };
type Sale = { item_id: string; customer_id?: string | null; cause_id?: string | null; currency: string; amount_minor: number; location?: string | null };
type Page = 'Inventory' | 'Donations' | 'Warehouse' | 'People' | 'Causes';

type OverviewProps = {
  items: Item[];
  donations: Donation[];
  donors: Person[];
  customers: Person[];
  causes: Cause[];
  sales: Sale[];
  categories: string[];
  navigate: (page: Page) => void;
  openSoldItems: () => void;
};

type Bar = { id?: string; label: string; value: number };

function countBy<T>(records: T[], key: (record: T) => string) {
  const counts = new Map<string, number>();
  for (const record of records) {
    const group = key(record);
    counts.set(group, (counts.get(group) ?? 0) + 1);
  }
  return counts;
}

function SectionCard({ name, icon, onOpen, actionLabel = 'Open ' + name, children }: {
  name: Page | 'Sales'; icon: ReactNode; onOpen: () => void; actionLabel?: string; children: ReactNode;
}) {
  return <section className={`panel overview-section ${name === 'Inventory' ? 'overview-inventory' : ''}`} aria-label={name + ' summary'}>
    <header className="overview-section-header">
      <span className="overview-section-icon" aria-hidden="true">{icon}</span>
      <h2>{name}</h2>
      <button className="text-button overview-section-link" onClick={onOpen}>{actionLabel}<ArrowRight size={15}/></button>
    </header>
    <div className="overview-section-content">{children}</div>
  </section>;
}

function Metrics({ values }: { values: { label: string; value: number | string }[] }) {
  return <dl className="overview-metrics">
    {values.map(({label, value}) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
  </dl>;
}

function Bars({ rows, format = String }: { rows: Bar[]; format?: (value: number) => string }) {
  const maximum = Math.max(1, ...rows.map(row => row.value));
  return <ul className="overview-bars">
    {rows.map(({id, label, value}) => <li key={id ?? label}>
      <span>{label}</span><strong>{format(value)}</strong>
      <span className="overview-bar-track" aria-hidden="true"><span style={{width:`${value / maximum * 100}%`}}/></span>
    </li>)}
  </ul>;
}

export default function Overview({items, donations, donors, customers, causes, sales, categories, navigate, openSoldItems}: OverviewProps) {
  const activeStock = items.filter(item => !completedStatuses.includes(item.status));
  const saleable = activeStock.filter(item => item.category === 'Re-sale' && item.status === 'available');
  const listed = saleable.filter(item => item.listed_online).length;
  const listedShare = saleable.length ? Math.round(listed / saleable.length * 100) : 0;
  const dropoffByBag = new Map(donations.map(bag => [bag.id, bag.dropoff_location]));
  const stockByDropoff = countBy(activeStock, item => dropoffByBag.get(item.donation_id) ?? '');
  const dropoffBars = dropoffLocations.map(label => ({label, value: stockByDropoff.get(label) ?? 0}));
  const stockWithoutDropoff = activeStock.length - dropoffBars.reduce((total, row) => total + row.value, 0);
  const bagsByStage = countBy(donations, bag => bag.status);
  const routes = countBy(activeStock, item => item.category);
  const recyclingBatches = items.filter(item => item.category === 'Dispose' && item.details?.piece_count && item.details?.weight_kg);
  const recycledPieces = recyclingBatches.reduce((total, item) => total + (item.details?.piece_count ?? 0), 0);
  const recycleWeights = new Map<string, number>();
  for (const item of recyclingBatches) {
    recycleWeights.set(item.donation_id, (recycleWeights.get(item.donation_id) ?? 0) + (item.details?.weight_kg ?? 0));
  }
  const activeDonors = donors.filter(person => !person.archived);
  const activeCustomers = customers.filter(person => !person.archived);
  const donorPreferences = countBy(activeDonors, person => person.contact_preference || 'none');
  const aedSales = sales.filter(sale => sale.currency === 'AED');
  const totalSales = aedSales.reduce((total, sale) => total + sale.amount_minor, 0);
  const salesByLocation = countBy(sales, sale => sale.location ?? '');
  const saleBars = saleLocations.map(label => ({label, value: salesByLocation.get(label) ?? 0}));
  const salesWithoutLocation = sales.length - saleBars.reduce((total, row) => total + row.value, 0);
  if (salesWithoutLocation) saleBars.push({label: 'Location not recorded', value: salesWithoutLocation});
  const causeNames = new Map(causes.map(cause => [cause.id, cause.name]));
  const causeTotals = new Map<string, number>();
  for (const sale of aedSales) {
    const id = sale.cause_id && causeNames.has(sale.cause_id) ? sale.cause_id : '';
    causeTotals.set(id, (causeTotals.get(id) ?? 0) + sale.amount_minor);
  }
  const contributions = Array.from(causeTotals, ([id, value]) => ({id, label: causeNames.get(id) || 'Unassigned', value}))
    .sort((a, b) => b.value - a.value);
  const sortingBags = donations.filter(bag => bag.status === 'sorting');

  return <div className="overview-dashboard">
    <SectionCard name="Sales" icon={<Receipt size={20}/>} onOpen={openSoldItems} actionLabel="View sold items">
      <Metrics values={[
        {label: 'Number of sales', value: sales.length},
        {label: 'Total sales amount', value: formatAED(totalSales)},
      ]}/>
      <h3>Sales by location</h3>
      <Bars rows={saleBars}/>
    </SectionCard>

    <SectionCard name="Inventory" icon={<Box size={20}/>} onOpen={() => navigate('Inventory')}>
      <Metrics values={[
        {label: 'Total inventory records', value: items.length},
        {label: 'In stock or processing', value: activeStock.length},
        {label: 'Ready for sale', value: saleable.length},
        {label: 'Items sold', value: new Set(sales.map(sale => sale.item_id)).size},
      ]}/>
      <div className="overview-inventory-charts">
        <div className="overview-chart overview-listing">
          <h3>Listed vs not listed</h3>
          <p className="overview-chart-note">Items ready for sale</p>
          {saleable.length ? <>
            <p className="overview-listing-percent"><strong>{listedShare}%</strong> listed online</p>
            <div className="overview-listing-track" aria-hidden="true"><span style={{width:`${listedShare}%`}}/></div>
            <dl className="overview-listing-key">
              <div><dt><i aria-hidden="true"/>Listed</dt><dd>{listed}</dd></div>
              <div><dt><i aria-hidden="true"/>Not listed</dt><dd>{saleable.length - listed}</dd></div>
            </dl>
          </> : <p className="overview-chart-note">No items are ready for online listing.</p>}
        </div>
        <div className="overview-chart overview-locations">
          <h3>Active stock by donation drop-off</h3>
          <p className="overview-chart-note">Items grouped by the location where their donation bag was received.</p>
          <Bars rows={dropoffBars}/>
          {stockWithoutDropoff > 0 && <p className="overview-chart-note overview-chart-footnote">Drop-off location not recorded for {stockWithoutDropoff} {stockWithoutDropoff === 1 ? 'item' : 'items'}.</p>}
        </div>
      </div>
    </SectionCard>

    <SectionCard name="Donations" icon={<ShoppingBag size={20}/>} onOpen={() => navigate('Donations')}>
      <Metrics values={[
        {label: 'Donations', value: donations.length},
        {label: 'Bags / boxes', value: donations.reduce((total, donation) => total + (donation.package_count ?? 1), 0)},
      ]}/>
      <h3>Donation stages</h3>
      <Bars rows={[
        {label: 'At reception', value: bagsByStage.get('received') ?? 0},
        {label: 'In transit', value: bagsByStage.get('in_transit') ?? 0},
        {label: 'Being sorted', value: bagsByStage.get('sorting') ?? 0},
        {label: 'Completed', value: bagsByStage.get('processed') ?? 0},
      ]}/>
    </SectionCard>

    <SectionCard name="Warehouse" icon={<Warehouse size={20}/>} onOpen={() => navigate('Warehouse')}>
      <Metrics values={[
        {label: 'Bags being sorted', value: sortingBags.length},
        {label: 'Items in service', value: activeStock.filter(item => item.status === 'in_service').length},
        {label: 'Measured intake (kg)', value: donations.reduce((total, donation) => total + (donation.inbound_kg ?? 0), 0).toLocaleString('en-AE', {maximumFractionDigits: 3})},
        {label: 'Counted donation items', value: donations.reduce((total, donation) => total + (donation.item_count ?? 0), 0)},
      ]}/>
      <h3>Sorted by weight (kg)</h3>
      <Bars rows={['Outlet', 'Donate', 'Recycle', ...(donations.some(donation => donation.route_weights_kg?.Dispose) ? ['Dispose'] : [])].map(route => ({
        label: route === 'Dispose' ? 'Historical disposal' : route,
        value: Math.round(donations.reduce((total, donation) => {
          const batchWeight = route === 'Recycle' ? recycleWeights.get(donation.id) : undefined;
          return total + (batchWeight ?? donation.route_weights_kg?.[route] ?? 0);
        }, 0) * 1000) / 1000,
      }))}/>
      {recyclingBatches.length>0&&<Metrics values={[{label: 'Pieces recorded for recycling', value: recycledPieces}]}/>}
      <h3>Active items by route</h3>
      <Bars rows={categories.map(category => ({label: category === 'Dispose' ? 'Recycle' : category === 'Clean' ? 'Wash' : category, value: routes.get(category) ?? 0}))}/>
    </SectionCard>

    <SectionCard name="People" icon={<Users size={20}/>} onOpen={() => navigate('People')}>
      <Metrics values={[
        {label: 'Active donors', value: activeDonors.length},
        {label: 'Active customers', value: activeCustomers.length},
        {label: 'Sales linked to a customer', value: sales.filter(sale => sale.customer_id).length},
      ]}/>
      <h3>Donor contact preferences</h3>
      <Bars rows={[
        {label: 'No contact', value: donorPreferences.get('none') ?? 0},
        {label: 'Email', value: donorPreferences.get('email') ?? 0},
        {label: 'Phone', value: donorPreferences.get('phone') ?? 0},
      ]}/>
    </SectionCard>

    <SectionCard name="Causes" icon={<Heart size={20}/>} onOpen={() => navigate('Causes')}>
      <Metrics values={[
        {label: 'Active causes', value: causes.filter(cause => !cause.archived).length},
        {label: 'Recorded sales', value: formatAED(totalSales)},
      ]}/>
      <h3>Sales proceeds by cause</h3>
      {contributions.length ? <Bars rows={contributions} format={formatAED}/> : <p className="overview-chart-note">No sales have been recorded yet.</p>}
    </SectionCard>
  </div>;
}
