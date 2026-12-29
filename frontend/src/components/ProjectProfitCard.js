/* What the quotation earns (admins only): each part's price against its cost. What the job really cost is project/ActualCostCard.js. A part without a cost on record is shown as "not
 * known" and left out of the margin, never counted as pure profit. */
import { useEffect, useState } from 'react';
import { Lock } from 'lucide-react';
import { invoicingAPI } from '../utils/api';
import { useAuth } from '../contexts/AuthContext';
import { Card, errText } from './kit/PageBits';
import { money } from './accounts/bits';

export default function ProjectProfitCard({ project, won }) {
  const { isAdmin } = useAuth();
  const [d, setD] = useState(null);
  const [why, setWhy] = useState('');
  const { id, price, updated_at: at } = project;
  useEffect(() => { if (isAdmin && price > 0) invoicingAPI.getProfit(id).then((r) => { setD(r.data); setWhy(''); }).catch((e) => setWhy(errText(e, 'Could not work it out'))); }, [id, isAdmin, price, at]);
  if (!isAdmin || !(price > 0)) return null;
  return (
    <Card title={<span className="flex items-center gap-1.5">{won ? 'Profit in the quotation' : 'Profit'}<Lock className="h-3.5 w-3.5 text-slate-400" /></span>} sub="Only admins see this" testid="profit-calculator-card">
      {why ? <p className="text-sm text-rose-700">{why}</p> : !d ? null : <>
        <div className="flex flex-wrap items-baseline gap-x-3"><span className={`font-['Outfit'] text-2xl font-semibold tabular-nums ${d.gross_profit < 0 ? 'text-rose-700' : 'text-slate-900'}`} data-testid="profit-gross-profit">{d.known > 0 ? money(Math.round(d.gross_profit)) : 'Not known'}</span>{d.gross_margin_pct != null && d.known > 0 && <span className="text-sm text-slate-600" data-testid="profit-gross-margin-pct">{d.gross_margin_pct}% of {money(Math.round(d.known))}</span>}</div>
        {d.unknown > 1 && <p className="mt-1 text-sm text-slate-600">{money(Math.round(d.unknown))} of the price has no cost on record{d.package ? ', because the system is sold at a package price' : ''}, so its profit isn’t known.</p>}
        <div className="-mx-1 mt-3 overflow-x-auto px-1"><table className="w-full text-sm" data-testid="profit-category-breakdown-table">
          <thead><tr className="border-b border-slate-200 text-xs text-slate-500"><th className="py-1.5 text-left font-medium">Part</th><th className="py-1.5 pl-3 text-right font-medium">Price</th><th className="py-1.5 pl-3 text-right font-medium">Cost</th><th className="py-1.5 pl-3 text-right font-medium">Profit</th></tr></thead>
          <tbody className="tabular-nums">{d.breakdown_by_category.map((c) => <tr key={`${c.kind}-${c.category}`} className="border-b border-slate-100 last:border-0"><td className="py-1.5 capitalize text-slate-700">{String(c.category).replace(/_/g, ' ')}</td><td className="whitespace-nowrap py-1.5 pl-3 text-right">{money(Math.round(c.sell))}</td><td className="whitespace-nowrap py-1.5 pl-3 text-right">{c.base_cost == null ? <span className="text-slate-500">not known</span> : money(Math.round(c.base_cost))}</td><td className="whitespace-nowrap py-1.5 pl-3 text-right">{c.margin_amount == null ? '—' : money(Math.round(c.margin_amount))}</td></tr>)}</tbody>
        </table></div>
      </>}
    </Card>
  );
}
