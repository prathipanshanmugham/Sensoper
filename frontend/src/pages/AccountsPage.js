/* Accounts: what is in hand, what came in, what went out, who still owes, and the GST. Figures come from every page (sales, projects,
 * maintenance contracts, payroll, loans); only what has no page of its own is typed here. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowDownLeft, ArrowUpRight, Wallet } from 'lucide-react';
import Can from '../components/Can';
import { Button } from '../components/ui/button';
import { PageHeader, PillTabs } from '../components/kit/PageBits';
import { useLiveRefresh } from '../lib/liveSync';
import Overview from '../components/accounts/Overview';
import Movements from '../components/accounts/Movements';
import Fixed from '../components/accounts/Fixed';
import Dues from '../components/accounts/Dues';
import Gst from '../components/accounts/Gst';
import { CountDialog, ReceiveDialog, SpendDialog } from '../components/accounts/MoneyDialogs';

const TABS = [['overview', 'Overview'], ['in', 'Money in'], ['out', 'Money out'], ['fixed', 'Fixed costs'], ['dues', 'Customer dues'], ['gst', 'GST']];
const OLD = { customer: 'dues', credits: 'dues', accounts: 'overview', expenses: 'out' };       // links saved from the older page

export default function AccountsPage() {
  const [sp, setSp] = useSearchParams();
  const asked = sp.get('section') || 'overview';
  const tab = TABS.some(([k]) => k === asked) ? asked : OLD[asked] || 'overview';
  const [refresh, setRefresh] = useState(0);
  const [receive, setReceive] = useState(false);
  const [spend, setSpend] = useState(null);       // which kind of payment
  const [count, setCount] = useState(null);       // { wallet, now, od }
  const again = useCallback(() => setRefresh((n) => n + 1), []);
  useLiveRefresh(['money'], again);
  const goto = (k) => { const n = new URLSearchParams(); if (k !== 'overview') n.set('section', k); setSp(n); window.scrollTo({ top: 0 }); };
  const enter = sp.get('enter');
  useEffect(() => {        // "Enter the bank balance" from Data check or the CEO report
    if (!enter) return;
    setCount({ wallet: enter === 'cash_on_hand' ? 'cash' : 'bank', now: null });
    const n = new URLSearchParams(sp); n.delete('enter'); setSp(n, { replace: true });
  }, [enter]);       // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="mx-auto max-w-6xl space-y-4 px-4 py-5" data-testid="accounts-page">
      <PageHeader icon={Wallet} title="Accounts">
        <Can module="module_credits" action="create">
          <Button onClick={() => setReceive(true)} className="h-11 flex-1 bg-emerald-600 px-4 text-white hover:bg-emerald-700 sm:flex-none" data-testid="receive-btn"><ArrowDownLeft className="mr-1.5 h-4 w-4" />Money received</Button>
          <Button onClick={() => setSpend('operational_expense')} variant="outline" className="h-11 flex-1 px-4 sm:flex-none" data-testid="spend-btn"><ArrowUpRight className="mr-1.5 h-4 w-4" />Money paid out</Button>
        </Can>
      </PageHeader>
      <PillTabs tabs={TABS} value={tab} onChange={goto} label="Accounts" testid="accounts-tab" />
      {tab === 'overview' && <Overview refresh={refresh} onCount={(wallet, now, od) => setCount({ wallet, now, od })} goto={goto} />}
      {(tab === 'in' || tab === 'out') && <Movements key={tab} side={tab} refresh={refresh} onChanged={again} />}
      {tab === 'fixed' && <Fixed refresh={refresh} onChanged={again} />}
      {tab === 'dues' && <Dues refresh={refresh} onChanged={again} />}
      {tab === 'gst' && <Gst refresh={refresh} onPaid={() => setSpend('gst_payment')} onChanged={again} />}
      <ReceiveDialog open={receive} onClose={() => setReceive(false)} onDone={again} />
      <SpendDialog open={!!spend} kind={spend || undefined} onClose={() => setSpend(null)} onDone={again} />
      <CountDialog open={!!count} wallet={count?.wallet} now={count?.now} od={count?.od} onClose={() => setCount(null)} onDone={again} />
    </div>
  );
}
