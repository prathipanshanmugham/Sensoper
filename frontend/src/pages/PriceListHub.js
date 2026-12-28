/* Price list: what items sell for, package prices by size, and rates for work. */
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { FileDown, History, Tags } from 'lucide-react';
import { Button } from '../components/ui/button';
import Can from '../components/Can';
import { PageHeader, PillTabs } from '../components/kit/PageBits';
import ItemPrices from '../components/pricelist/ItemPrices';
import Packages from '../components/pricelist/Packages';
import WorkRates from '../components/pricelist/WorkRates';

const TABS = [['products', 'Items'], ['slabs', 'Packages'], ['services', 'Work rates']];

export default function PriceListHub() {
  const [sp, setSp] = useSearchParams();
  const [dialog, setDialog] = useState('');          // bulk | history | pdf
  const tab = TABS.some(([k]) => k === sp.get('tab')) ? sp.get('tab') : 'products';
  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-5" data-testid="price-list-hub">
      <PageHeader icon={Tags} title="Price list">{tab === 'products' && <>
        <Button variant="outline" className="h-11" onClick={() => setDialog('history')} data-testid="pricelist-history-btn"><History className="mr-1.5 h-4 w-4" />Changes</Button>
        <Can module="module_pricelist" action="export"><Button variant="outline" className="h-11" onClick={() => setDialog('pdf')} data-testid="pricelist-generate-pdf-btn"><FileDown className="mr-1.5 h-4 w-4" />PDF</Button></Can></>}
      </PageHeader>
      <PillTabs tabs={TABS} value={tab} onChange={(k) => setSp(k === 'products' ? {} : { tab: k }, { replace: true })} label="Price list" testid="pl-tab" />
      {tab === 'products' ? <ItemPrices dialog={dialog} onDialog={setDialog} /> : tab === 'slabs' ? <Packages /> : <WorkRates />}
    </div>
  );
}
