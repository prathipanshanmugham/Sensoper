/* How a kit's one price is made, line by line: cost, margin, GST. For us only; the customer's paper shows the right-hand names and one price. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { catalogueAPI, inventoryAPI } from '../utils/api';
import { buildKitPresentation, buildKitSalesBreakdown } from '../utils/kitQuotationPDF';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/sheet';
import { errText, inr, Loading } from './kit/PageBits';
import { Facts } from './project/bits';

const pct = (v) => (v == null ? 'not set' : `${Math.round(v * 10) / 10}%`);

function Lines({ title, rows, total }) {
  if (!rows.length) return null;
  return (
    <section>
      <div className="flex items-baseline justify-between gap-3"><p className="text-sm font-semibold text-slate-900">{title}</p><p className="text-sm font-semibold tabular-nums text-slate-900">{inr(total)}</p></div>
      <ul className="mt-1 divide-y divide-slate-100">
        {rows.map((l, i) => (
          <li key={i} className="flex justify-between gap-3 py-2 text-sm">
            <span className="min-w-0"><span className="block text-slate-900">{l.qty > 1 ? `${l.qty} × ` : ''}{l.name}</span>
              <span className={`block text-xs ${l.missing ? 'text-amber-800' : 'text-slate-500'}`}>Cost {inr(l.line_cost)}, margin {pct(l.margin_pct)}, GST {pct(l.gst_pct)}</span></span>
            <span className="shrink-0 tabular-nums text-slate-900">{inr(l.line_with_margin)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function KitPriceExplainerModal({ project, open, onClose }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    if (!open) return undefined;
    let live = true;
    Promise.all([catalogueAPI.getConfig(), catalogueAPI.addonGroups(), inventoryAPI.getItems({}).catch(() => ({ data: [] }))])
      .then(([c, g, i]) => { if (live) setD({ config: c.data, groups: g.data, names: Object.fromEntries((i.data || []).map((x) => [x.id, x.name])) }); })
      .catch((e) => toast.error(errText(e, 'Could not work out the price')));
    return () => { live = false; };
  }, [open]);
  if (!open) return null;
  const ours = d && buildKitSalesBreakdown(project, d.config, d.groups), theirs = d && buildKitPresentation(project, d.config, d.groups, d.names), t = ours?.totals, p = theirs?.parts;
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl" data-testid="kit-explainer-modal">
        <SheetHeader className="border-b border-slate-100 px-5 pb-3 pt-5 text-left"><SheetTitle className="pr-6 font-['Outfit']">How the price is made</SheetTitle><SheetDescription>For us only. Don’t show this to the customer.</SheetDescription></SheetHeader>
        {!d ? <Loading /> : (
          <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
            <Lines title="The system" rows={ours.system.lines} total={ours.system.withMargin} />
            <Lines title="Other items" rows={ours.core.lines} total={ours.core.withMargin} />
            {ours.groups.map((g) => <Lines key={g.name} title={g.show_on_pdf ? g.name : `${g.name} (not named to the customer)`} rows={g.lines} total={g.withMargin} />)}
            <section data-testid="explainer-totals"><p className="mb-1 text-sm font-semibold text-slate-900">Together</p>
              <Facts rows={[['What it costs us', inr(t.rawCost)], ['Our margin', `${inr(t.netMarginRupees)}, ${pct(t.netMarginPct)} on cost`], ['Before GST', inr(t.rawWithMargin)], ['GST', inr(t.gst)], [Math.abs(p.roundOff) >= 0.5 ? 'Round off' : '', Math.abs(p.roundOff) >= 0.5 && inr(p.roundOff)],
                ['The customer pays us', <b key="v" data-testid="explainer-customer-net-payable">{inr(p.payUs)}</b>], [p.subsidyToUs ? 'The government pays us' : 'Subsidy they get from the government', p.subsidy > 0 && inr(p.subsidy)]]} /></section>
            <section><p className="mb-1 text-sm font-semibold text-slate-900">What the customer reads</p>
              <p className="text-sm text-slate-800">{theirs.systemLine.name}, {inr(theirs.systemLine.price)}</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-700">{theirs.systemLine.inclusions.map((x, i) => <li key={i}>{x}</li>)}</ul>
              {theirs.addonGroupLines.map((g) => <div key={g.name} className="mt-2"><p className="text-sm text-slate-800">{g.name}, {inr(g.price)}</p><ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-700">{g.inclusions.map((x, i) => <li key={i}>{x}</li>)}</ul></div>)}
            </section>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
