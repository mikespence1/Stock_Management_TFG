import { afterEach, expect, test, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App } from './main';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

test('Inventory has its own primary action even from an old layout bookmark',async()=>{
 const originalUrl=window.location.href;
 setup();
 try{
   window.history.replaceState(null,'','/?page=inventory&layout=original');
   render(<App/>);
   expect(await screen.findByRole('heading',{name:'Inventory'})).toBeTruthy();
   expect(screen.getByRole('button',{name:'Scan QR'})).toBeTruthy();
   expect(screen.queryByRole('button',{name:'Sort an item'})).toBeNull();
   expect(screen.queryByRole('button',{name:/layout/i})).toBeNull();
 }finally{
   window.history.replaceState(null,'',originalUrl);
 }
});

test('overview groups active items by donation drop-off and sales by the recorded sale location',async()=>{
 const {data}=setup();
 Object.assign(data.donations[0],{dropoff_location:'DIP'});
 const sample={reference:'ITM-BOOK',donation_id:'bag-1',category:'Re-sale',item_type:'book',title:'Test book',status:'available',
   details:{},location:'Shelf A',created_at:'2026-11-14T00:00:00Z'};
 data.items.push(
   {...sample,id:'listed',listed_online:true},
   {...sample,id:'unlisted',listed_online:false},
   {...sample,id:'sold',status:'sold',location:'No longer in stock'},
   {...sample,id:'deleted',archived:true,location:'Deleted shelf'},
 );
 data.sales.push({item_id:'sold',cause_id:'cause-1',amount_minor:2500,currency:'AED',location:'Times Square'});
 data.sales.push({item_id:'legacy',amount_minor:1500,currency:'AED'});
 render(<App/>);
 fireEvent.click((await screen.findAllByRole('button',{name:'Overview'}))[0]);
 const inventory=within(screen.getByRole('region',{name:'Inventory summary'}));
 const metric=(label:string)=>inventory.getByText(label).nextElementSibling?.textContent;
 expect(metric('Total inventory records')).toBe('3');
 expect(metric('In stock or processing')).toBe('2');
 expect(metric('Items sold')).toBe('2');
 expect(metric('Listed')).toBe('1');
 expect(metric('Not listed')).toBe('1');
 expect(metric('DIP')).toBe('2');
 expect(metric('Sustainability Hub')).toBe('0');
 expect(metric('Times Square')).toBe('0');
 expect(metric('The Palm')).toBe('0');
 expect(inventory.queryByText('Shelf A')).toBeNull();
 const panels=screen.getAllByRole('region');
 expect(panels.slice(0,2).map(panel=>panel.getAttribute('aria-label'))).toEqual(['Sales summary','Inventory summary']);
 expect(screen.queryByRole('region',{name:'Overview date filter'})).toBeNull();
 const sales=within(screen.getByRole('region',{name:'Sales summary'}));
 expect(sales.getByText('Number of sales').nextElementSibling?.textContent).toBe('2');
 expect(sales.getByText('Total sales amount').nextElementSibling?.textContent).toBe('AED 40.00');
 expect(sales.getByText('Times Square').nextElementSibling?.textContent).toBe('1');
 expect(sales.getByText('Location not recorded').nextElementSibling?.textContent).toBe('1');
 for(const section of ['Donations','Warehouse','People','Causes']){
   expect(screen.getByRole('region',{name:section+' summary'})).toBeTruthy();
 }
 expect(screen.queryByText('Give these bags their next step')).toBeNull();
 expect(screen.queryByRole('region',{name:'Process guide summary'})).toBeNull();
});

test('the Android admin menu opens Process guide and the app saves Shopify drafts',async()=>{
 const {data,fetchMock}=setup();
 const saveJsonFile=vi.fn();
 vi.stubGlobal('GivingFlowAndroid',{saveJsonFile});
 data.items.push({id:'item-1',reference:'ITM-ABC123',donation_id:'bag-1',category:'Re-sale',item_type:'book',
   title:'Test book',status:'available',details:{},location:'Shelf',version:1,created_at:'2026-11-14T00:00:00Z'});
 const originalFetch=fetchMock.getMockImplementation()!;
 fetchMock.mockImplementation(async(url,options)=>{
   if(url==='/api/items/item-1/shopify-export')return {ok:true,json:async()=>({title:'Test book'})};
   return originalFetch(url,options);
 });
 render(<App/>);
 const navigation=within(await screen.findByRole('navigation',{name:'Mobile workspace'}));
 fireEvent.click(navigation.getByText('More'));
 fireEvent.click(navigation.getByRole('button',{name:'Process guide'}));
 expect(screen.getByRole('heading',{name:'Process guide',level:1})).toBeTruthy();
 fireEvent.click(navigation.getByRole('button',{name:'Inventory'}));
 fireEvent.click(await screen.findByRole('button',{name:/Test book/}));
 const drawer=within(screen.getByRole('dialog',{name:'Test book'}));
 const draft=drawer.getByRole('button',{name:'Shopify draft'});
 expect(draft.previousElementSibling).toBe(drawer.getByRole('button',{name:'Move location'}));
 expect(draft.nextElementSibling).toBe(drawer.getByRole('button',{name:'Delete item'}));
 fireEvent.click(draft);
 await waitFor(()=>expect(saveJsonFile).toHaveBeenCalledWith('ITM-ABC123-shopify-draft.json',JSON.stringify({title:'Test book'},null,2)));
});

test('individual product QR uses the fitted preview and native print action',async()=>{
 const {data}=setup();
 const printLabels=vi.fn();
 vi.stubGlobal('GivingFlowAndroid',{printLabels});
 data.items.push({id:'item-1',reference:'ITM-SHIRT',donation_id:'bag-1',category:'Clean',item_type:'clothing',
   title:'Test shirt',status:'awaiting_service',details:{},location:'Shelf',version:1,created_at:'2026-11-14T00:00:00Z'});
 render(<App/>);
 fireEvent.click((await screen.findAllByRole('button',{name:'Inventory'}))[0]);
 fireEvent.click(await screen.findByRole('button',{name:/Test shirt/}));
 fireEvent.click(within(screen.getByRole('dialog',{name:'Test shirt'})).getByRole('button',{name:'View & print QR label'}));
 const preview=screen.getByRole('dialog',{name:'Product QR'});
 expect(preview.classList.contains('single-label-modal')).toBe(true);
 expect(within(preview).getByTitle('Product QR label').getAttribute('src')).toBe('/api/labels?ids=item-1#native');
 fireEvent.click(within(preview).getByRole('button',{name:'Print product label'}));
 expect(printLabels).toHaveBeenCalledWith('item-1');
});

test('desktop opens Donations and both avatars show the signed-in staff initials',async()=>{
 const {data}=setup();
 vi.stubGlobal('matchMedia',vi.fn(()=>({matches:false})));
 data.staff.name='Jen Sault';
 render(<App/>);
 await screen.findByRole('button',{name:'Receive donation'});
 expect(screen.getByRole('button',{name:'Open people'}).textContent).toBe('JS');
 expect(within(screen.getByRole('complementary')).getByText('JS')).toBeTruthy();
});

test('Android users land on Donations and can edit inventory without a delete action',async()=>{
 const {data}=setup();
 data.staff.role='user';
 vi.stubGlobal('GivingFlowAndroid',{});
 data.items.push({id:'item-1',reference:'ITM-BOOK',donation_id:'bag-1',category:'Re-sale',item_type:'book',
   title:'Test book',status:'available',details:{},location:'Shelf',version:1,created_at:'2026-11-14T00:00:00Z'});
 render(<App/>);
 await screen.findByRole('button',{name:'Receive donation'});
 const navigation=within(screen.getByRole('navigation',{name:'Mobile workspace'}));
 expect(navigation.getAllByRole('button').map(button=>button.querySelector('span')?.textContent))
   .toEqual(['Donations','Warehouse','Inventory']);
 expect(navigation.queryByText('More')).toBeNull();
 fireEvent.click(navigation.getByRole('button',{name:'Inventory'}));
 fireEvent.click(await screen.findByRole('button',{name:/Test book/}));
 const item=within(screen.getByRole('dialog',{name:'Test book'}));
 expect(item.getByRole('button',{name:'Edit item'})).toBeTruthy();
 expect(item.queryByRole('button',{name:'Delete item'})).toBeNull();
});

test('admins edit an existing account from Accounts',async()=>{
 const {fetchMock}=setup();
 const account={id:'user-1',name:'Original name',email:'original-user',role:'user'};
 const originalFetch=fetchMock.getMockImplementation()!;
 fetchMock.mockImplementation(async(url,options)=>{
   if(url==='/api/staff')return {ok:true,json:async()=>[account]};
   if(url==='/api/staff/user-1'){
     if(options.method==='DELETE')return {ok:true,json:async()=>({ok:true})};
     expect(options.method).toBe('PUT');
     expect(JSON.parse(options.body)).toEqual({name:'Updated name',username:'updated-user'});
     return {ok:true,json:async()=>({...account,name:'Updated name',email:'updated-user'})};
   }
   return originalFetch(url,options);
 });
 render(<App/>);
 fireEvent.click((await screen.findAllByRole('button',{name:'Accounts'}))[0]);
 fireEvent.click(await screen.findByRole('button',{name:'Edit account'}));
 const dialog=within(screen.getByRole('dialog',{name:'Edit account'}));
 const displayName=dialog.getByLabelText('Display name') as HTMLInputElement;
 const username=dialog.getByLabelText('Username') as HTMLInputElement;
 expect(displayName.value).toBe('Original name');
 expect(username.value).toBe('original-user');
 fireEvent.change(displayName,{target:{value:'Updated name'}});
 fireEvent.change(username,{target:{value:'updated-user'}});
 fireEvent.click(dialog.getByRole('button',{name:'Save changes'}));
 const updated=within(await screen.findByRole('row',{name:/Updated name updated-user/}));
 expect(updated.getByRole('button',{name:'Reset password'})).toBeTruthy();
 fireEvent.click(updated.getByRole('button',{name:'Delete account'}));
 const confirmation=within(screen.getByRole('dialog',{name:'Delete account'}));
 expect(confirmation.getByText('Updated name')).toBeTruthy();
 fireEvent.click(confirmation.getByRole('button',{name:'Delete account'}));
 await waitFor(()=>expect(screen.queryByRole('row',{name:/Updated name updated-user/})).toBeNull());
});

test('inventory deletion requires the exact confirmation',async()=>{
 const {data,fetchMock}=setup();
 data.items.push({id:'item-1',reference:'ITM-SHIRT',donation_id:'bag-1',category:'Donate',item_type:'clothing',
   title:'Test shirt',status:'awaiting_donation',details:{},location:'Shelf',version:1,created_at:'2026-11-14T00:00:00Z'});
 const originalFetch=fetchMock.getMockImplementation()!;
 fetchMock.mockImplementation(async(url,options)=>{
   if(url==='/api/items/item-1'&&options.method==='DELETE'){
     expect(JSON.parse(options.body)).toEqual({confirmation:'DELETE',version:1});
     data.items[0].archived=true;
     return {ok:true,json:async()=>structuredClone(data.items[0])};
   }
   return originalFetch(url,options);
 });
 render(<App/>);
 fireEvent.click((await screen.findAllByRole('button',{name:'Inventory'}))[0]);
 fireEvent.click(await screen.findByRole('button',{name:/Test shirt/}));
 fireEvent.click(within(screen.getByRole('dialog',{name:'Test shirt'})).getByRole('button',{name:'Delete item'}));
 const confirmation=within(screen.getByRole('dialog',{name:'Delete inventory item'}));
 const input=confirmation.getByLabelText('Type DELETE to confirm');
 const button=confirmation.getByRole('button',{name:'Delete item'}) as HTMLButtonElement;
 fireEvent.change(input,{target:{value:'delete'}});
 expect(button.disabled).toBe(true);
 fireEvent.change(input,{target:{value:'DELETE'}});
 fireEvent.click(button);
 await waitFor(()=>expect(screen.queryByRole('button',{name:/Test shirt/})).toBeNull());
});

test('an open workspace picks up listing changes from another workspace',async()=>{
 const {data,fetchMock}=setup();
 data.items.push({id:'item-1',reference:'ITM-SHIRT',donation_id:'bag-1',category:'Re-sale',item_type:'clothing',
   title:'Test shirt',status:'available',listed_online:false,details:{},location:'Shelf',version:1,created_at:'2026-11-14T00:00:00Z'});
 const originalFetch=fetchMock.getMockImplementation()!;
 fetchMock.mockImplementation(async(url, options)=>{
   if(url==='/api/items/item-1/action'){
     const item=data.items[0];
     expect(JSON.parse(options.body)).toMatchObject({action:'toggle_online',version:item.version});
     item.listed_online=!item.listed_online;
     item.version+=1;
     return {ok:true,json:async()=>structuredClone(item)};
   }
   return originalFetch(url,options);
 });
 const first=within(render(<App/>).container);
 const second=within(render(<App/>).container);
 for(const workspace of [first,second]){
   fireEvent.click(await workspace.findByRole('button',{name:/Test shirt/}));
   expect(within(workspace.getByRole('dialog')).getByText('Not listed')).toBeTruthy();
 }
 fireEvent.click(within(first.getByRole('dialog')).getByRole('button',{name:'Change'}));
 const list=within(first.getByRole('dialog',{name:'Mark listed'}));
 fireEvent.change(list.getByLabelText('Confirm stock location'),{target:{value:'DIP'}});
 fireEvent.click(list.getByRole('button',{name:'Save'}));
 await waitFor(()=>expect(first.queryByRole('dialog',{name:'Mark listed'})).toBeNull());
 await within(first.getByRole('dialog')).findByText('Listed');
 await within(second.getByRole('dialog')).findByText('Listed',{}, {timeout:4000});
 fireEvent.click(within(second.getByRole('dialog')).getByRole('button',{name:'Change'}));
 fireEvent.click(within(second.getByRole('dialog',{name:'Mark not listed'})).getByRole('button',{name:'Save'}));
 await waitFor(()=>expect(second.queryByRole('dialog',{name:'Mark not listed'})).toBeNull());
 await within(second.getByRole('dialog')).findByText('Not listed');
 fireEvent(window,new Event('focus'));
 await within(first.getByRole('dialog')).findByText('Not listed');
});

test('donation intake captures the declaration and the package count without a cause or donation type',async()=>{
 const {fetchMock}=setup();
 render(<App/>);
 await screen.findByRole('button',{name:/Being sorted/});
 fireEvent.click(screen.getAllByRole('button',{name:'Donations'})[0]);
 fireEvent.click(screen.getByRole('button',{name:'Receive donation'}));
 const form=await screen.findByRole('dialog',{name:'Receive a donation'});
 expect(within(form).queryByRole('combobox',{name:/Favoured causes/})).toBeNull();
 expect(within(form).queryByRole('radio',{name:'Books'})).toBeNull();
 fireEvent.change(within(form).getByLabelText('Donor name *'),{target:{value:'Test Donor'}});
 fireEvent.change(within(form).getByLabelText('Received at *'),{target:{value:'Times Square'}});
 fireEvent.change(within(form).getByLabelText('Number of bags / boxes'),{target:{value:'3'}});
 fireEvent.click(within(form).getByRole('checkbox',{name:/no dangerous or illegal objects/}));
 fireEvent.click(within(form).getByRole('button',{name:'Save & create bag label'}));
 await waitFor(()=>expect(fetchMock.mock.calls.some(([url])=>url==='/api/donations')).toBe(true));
 const call=fetchMock.mock.calls.find(([url])=>url==='/api/donations')!;
 expect(JSON.parse(call[1].body)).toMatchObject({location:'Times Square',package_count:3,accepted_declaration:true});
});
test('Donations lists named donor bags and Warehouse retains anonymous bags',async()=>{
 const {data}=setup();
 data.donations.push({...data.donations[0],id:'no-donor-bag',reference:'BAG-NO-DONOR',donor_id:''});
 data.donations.push(Object.assign({...data.donations[0],id:'anonymous-bag',reference:'BAG-ANONYMOUS'}, {anonymous:true}));
 render(<App/>);
 fireEvent.click((await screen.findAllByRole('button',{name:'Donations'}))[0]);
 expect(screen.getByRole('button',{name:'BAG-ORIGINAL'})).toBeTruthy();
 expect(screen.queryByRole('button',{name:'BAG-ANONYMOUS'})).toBeNull();
 expect(screen.queryByRole('button',{name:'BAG-NO-DONOR'})).toBeNull();
 fireEvent.click(screen.getAllByRole('button',{name:/^Warehouse/})[0]);
 fireEvent.click(screen.getByRole('button',{name:/Being sorted/}));
 expect(within(screen.getByRole('dialog',{name:'Choose a donation bag'})).getByText('BAG-ANONYMOUS')).toBeTruthy();
});

test('warehouse cards and bag filters omit hidden bags and keep sorting separate from pending',async()=>{
 const {data}=setup();
 const first=data.donations[0];
 Object.assign(data.donations[1],{warehouse_hidden:true});
 for(const status of ['sorting','processed']){
   data.donations.push({...first,id:'hidden-'+status,reference:'BAG-HIDDEN-'+status.toUpperCase(),status,warehouse_hidden:true} as typeof first);
 }
 render(<App/>);
 const pending=await screen.findByRole('button',{name:/Bags to process 0/});
 const sorting=screen.getByRole('button',{name:/Being sorted 1/});
 const completed=screen.getByRole('button',{name:/Completed bags 0/});
 fireEvent.click(pending);
 let picker=within(screen.getByRole('dialog',{name:'Choose a donation bag'}));
 expect(picker.getByText(/No bags at this stage/)).toBeTruthy();
 fireEvent.change(picker.getByLabelText('Bag stage'),{target:{value:'all'}});
 expect(picker.getByText('BAG-ORIGINAL')).toBeTruthy();
 expect(picker.queryByText('BAG-SECOND')).toBeNull();
 expect(picker.queryByText(/BAG-HIDDEN/)).toBeNull();
 fireEvent.click(picker.getByRole('button',{name:'Close dialog'}));
 fireEvent.click(sorting);
 picker=within(screen.getByRole('dialog',{name:'Choose a donation bag'}));
 expect(picker.getByText('BAG-ORIGINAL')).toBeTruthy();
 expect(picker.queryByText('BAG-HIDDEN-SORTING')).toBeNull();
 fireEvent.click(picker.getByRole('button',{name:'Close dialog'}));
 fireEvent.click(completed);
 picker=within(screen.getByRole('dialog',{name:'Choose a donation bag'}));
 expect(picker.getByText(/No bags at this stage/)).toBeTruthy();
});

function setup(){
 vi.stubGlobal('matchMedia',vi.fn(()=>({matches:true})));
 const data={staff:{name:'Test Staff',email:'staff@example.com',role:'admin'},database:'postgresql',donors:[{id:'donor-1',name:'Original Donor'}],customers:[],items:[] as any[],sales:[] as any[],causes:[{id:'cause-1',name:'Community Fund'}],events:[],donations:[{id:'bag-1',reference:'BAG-ORIGINAL',donor_id:'donor-1',status:'sorting',created_at:'2026-11-14T00:00:00Z',location:'Warehouse'},{id:'bag-2',reference:'BAG-SECOND',donor_id:'donor-1',status:'in_transit',created_at:'2026-11-14T01:00:00Z',location:'Van'}]};
 const fetchMock=vi.fn(async(input:any,options:any)=>{
   const url=String(input);let body:any=data;
   if(url.startsWith('/api/resolve'))body={kind:'donation',id:url.includes('WRONG')?'bag-1':'bag-2'};
   if(url==='/api/donations/bag-2/action'){expect(JSON.parse(options.body).action).toBe('receive');data.donations[1].status='sorting';body=data.donations[1];}
   return {ok:true,json:async()=>structuredClone(body)};
 });
 vi.stubGlobal('fetch',fetchMock);return {data,fetchMock};
}

async function openPhotoSuggestionForm(suggestion:Record<string,any>, localQwen=false, retailMatch?: Record<string,any>){
 const {data,fetchMock}=setup();
 Object.assign(data,{photo_ai_chatgpt_import:true});
 if(localQwen)Object.assign(data,{photo_ai_available:true,photo_ai_local_model:'qwen2.5vl:3b'});
 if(retailMatch)Object.assign(data,{retail_lookup_available:true});
 Object.assign(data.donations[0],{dropoff_location:'DIP'});
 data.causes.unshift({id:'archived-cause',name:'Old fund',archived:true} as any);
 const originalFetch=fetchMock.getMockImplementation()!;
 let photoCount=0;
 fetchMock.mockImplementation(async(url,options)=>{
   if(url==='/api/retail-lookup')return {ok:true,json:async()=>({matches:[retailMatch]})};
   if(url==='/api/uploads')return {ok:true,json:async()=>({filename:`photo-${++photoCount}.jpg`})};
   if(url==='/api/photo-suggestions/import'){
     expect(JSON.parse(options.body).result).toBe(JSON.stringify(suggestion));
     return {ok:true,json:async()=>suggestion};
   }
   if(url==='/api/photo-suggestions'){
     const body=JSON.parse(options.body);
     expect(body.donation_id).toBe('bag-1');
     expect(body.photos).toHaveLength(3);
     expect(body.product_only_confirmed).toBe(true);
     return {ok:true,json:async()=>suggestion};
   }
   if(url==='/api/items'){
     const body=JSON.parse(options.body);
     const item={...body,id:'new-item',reference:'ITM-NEW',status:'available',details:body};
     data.items.push(item);
     return {ok:true,json:async()=>item};
   }
   return originalFetch(url,options);
 });
 render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Being sorted/}));
 fireEvent.click(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('button',{name:/Open manually/}));
 fireEvent.click(within(await screen.findByRole('dialog',{name:'BAG-ORIGINAL'})).getByRole('button',{name:'Sort an item'}));
 const form=await screen.findByRole('dialog',{name:'Sort an item'});
 for(let index=1;index<=3;index++){
   fireEvent.change(within(form).getByLabelText('Library'),{target:{files:[new File(['photo'],`${index}.jpg`,{type:'image/jpeg'})]}});
   await within(form).findByRole('img',{name:`Item photo ${index}`});
 }
 fireEvent.click(within(form).getByRole('checkbox',{name:/I checked these photos/}));
 if(!localQwen)fireEvent.click(within(form).getByText('Use my ChatGPT account'));
 return {form,fetchMock};
}

test('prices a verified RRP with the luxury checkbox and preserves an editable asking price',async()=>{
 const suggestion={item_type:'clothing',title:'Blue jeans',clothing_type:'Jeans',brand:'Test Brand',
   description:'Blue denim jeans.\nMaterial composition: 98% Cotton, 2% Elastane.',
   materials:[{name:'Cotton',percent:98},{name:'Elastane',percent:2}]};
 const match={title:'Test Brand J40 jeans',retailer:'Retailer',url:'https://retailer.example/j40',amount_fils:36500,previous_price:true};
 const {form,fetchMock}=await openPhotoSuggestionForm(suggestion,true,match);
 const controls=within(form);
 await controls.findByRole('button',{name:'Search for RRP'});
 fireEvent.change(controls.getByLabelText('Product search'),{target:{value:'Test Brand J40 jeans'}});
 fireEvent.click(controls.getByRole('button',{name:'Search for RRP'}));
 const select=await controls.findByRole('button',{name:'Use as verified RRP'});
 expect(controls.getByRole('link',{name:match.title}).getAttribute('href')).toBe(match.url);
 expect(JSON.parse(fetchMock.mock.calls.find(([url])=>url==='/api/retail-lookup')![1].body)).toEqual({query:'Test Brand J40 jeans'});
 fireEvent.click(select);
 fireEvent.click(controls.getByRole('button',{name:'Apply item details'}));
 expect((controls.getByLabelText('Suggested description (editable)') as HTMLTextAreaElement).value).toContain('98% Cotton, 2% Elastane');
 const asking=controls.getByLabelText('Asking price (AED, editable)') as HTMLInputElement;
 const luxury=within(controls.getByRole('group',{name:'Resale pricing'})).getByRole('checkbox',{name:'Luxury Item?'});
 expect(asking.value).toBe('60');
 fireEvent.click(luxury);
 expect(asking.value).toBe('80');
 fireEvent.change(asking,{target:{value:'73.5'}});
 fireEvent.click(luxury);
 expect(asking.value).toBe('73.5');
 fireEvent.click(controls.getByRole('button',{name:'Use suggestion'}));
 expect(asking.value).toBe('60');
 fireEvent.click(luxury);
 fireEvent.change(asking,{target:{value:'73.5'}});
 fireEvent.submit(form.querySelector('form')!);
 await waitFor(()=>expect(fetchMock.mock.calls.some(([url])=>url==='/api/items')).toBe(true));
 expect(JSON.parse(fetchMock.mock.calls.find(([url])=>url==='/api/items')![1].body)).toMatchObject({
   original_retail_fils:36500,retail_source_url:match.url,retail_price_basis:'exact',luxury:true,asking_price_minor:7350,
   description:suggestion.description,materials:suggestion.materials,
 });
});

test('Qwen automatically analyses the checked photo set once and fills the form without ChatGPT',async()=>{
 const suggestion={item_type:'clothing',title:'Blue jeans',clothing_type:'Jeans',colour:'Blue',brand:'Test Brand',condition:'excellent',
   material:'Cotton',materials:[{name:'Cotton',percent:100}],materials_unknown:false};
 const {form,fetchMock}=await openPhotoSuggestionForm(suggestion,true);
 const apply=await within(form).findByRole('button',{name:'Apply item details'});
 expect(within(form).getByRole('button',{name:'Generate Item Description'})).toBeTruthy();
 expect((within(form).getByLabelText('Material on care label') as HTMLSelectElement).value).toBe('Cotton');
 expect((within(form).getByLabelText('Colour') as HTMLSelectElement).value).toBe('Blue');
 expect((within(form).getByLabelText('Clothing type') as HTMLSelectElement).value).toBe('Jeans');
 expect((within(form).getByLabelText('Brand on label') as HTMLInputElement).value).toBe('Test Brand');
 fireEvent.change(within(form).getByLabelText('Colour'),{target:{value:'Grey'}});
 expect(within(form).queryByText('Use my ChatGPT account')).toBeNull();
 expect(within(form).queryByLabelText('Prompt for ChatGPT')).toBeNull();
 expect(fetchMock.mock.calls.filter(([url])=>url==='/api/photo-suggestions')).toHaveLength(1);
 expect(fetchMock.mock.calls.some(([url])=>url==='/api/photo-suggestions/import')).toBe(false);
 fireEvent.click(apply);
 expect((within(form).getByLabelText('Material on care label') as HTMLSelectElement).value).toBe('Cotton');
 expect((within(form).getByLabelText('Colour') as HTMLSelectElement).value).toBe('Grey');
 fireEvent(window,new Event('focus'));
 await waitFor(()=>expect(fetchMock.mock.calls.filter(([url])=>url==='/api/bootstrap').length).toBeGreaterThan(1));
 expect(fetchMock.mock.calls.filter(([url])=>url==='/api/photo-suggestions')).toHaveLength(1);
 fireEvent.click(within(form).getByRole('button',{name:'Remove photo 3'}));
 expect((within(form).getByRole('checkbox',{name:/I checked these photos/}) as HTMLInputElement).checked).toBe(false);
 fireEvent.change(within(form).getByLabelText('Library'),{target:{files:[new File(['photo'],'replacement.jpg',{type:'image/jpeg'})]}});
 await within(form).findByRole('img',{name:'Item photo 3'});
 expect(fetchMock.mock.calls.filter(([url])=>url==='/api/photo-suggestions')).toHaveLength(1);
 fireEvent.click(within(form).getByRole('checkbox',{name:/I checked these photos/}));
 await within(form).findByRole('button',{name:'Apply item details'});
 expect(fetchMock.mock.calls.filter(([url])=>url==='/api/photo-suggestions')).toHaveLength(2);
});

test.each([
 {name:'100% cotton',material:'Cotton',materials:[{name:'Cotton',percent:100}],materials_unknown:false,mode:'Cotton'},
 {name:'a readable blend',material:'Mix of materials / Other',materials:[{name:'Cotton',percent:98},{name:'Elastane',percent:2}],materials_unknown:false,mode:'blend'},
 {name:'an unreadable label',material:'Mix of materials / Other',materials:[],materials_unknown:true,mode:'blend'},
])('pasted photo JSON fills and saves $name, the sourced RRP and the default location and cause',async sample=>{
 const suggestion={item_type:'clothing',title:'Blue jeans',description:'Blue denim jeans.',clothing_type:'Jeans',colour:'Blue',brand:'Test Brand',author:null,
   material:sample.material,materials:sample.materials,materials_unknown:sample.materials_unknown,condition:'excellent',route:'Re-sale',
   retail_aed_fils:35000,retail_source_url:'https://retailer.example/jeans',retail_price_basis:'exact'};
 const {form,fetchMock}=await openPhotoSuggestionForm(suggestion);
 const prompt=(within(form).getByLabelText('Prompt for ChatGPT') as HTMLTextAreaElement).value;
 for(const required of ['RRP','Search the web','Dark Blue','resolve to Blue','materials_unknown','"Cotton","percent":100','Excellent, Very good, Good, Fair'])expect(prompt).toContain(required);
 expect((within(form).getByLabelText('Stock location *') as HTMLSelectElement).value).toBe('Sustainability Hub');
 expect((within(form).getByLabelText('Supporting cause *') as HTMLSelectElement).value).toBe('cause-1');
 fireEvent.change(within(form).getByLabelText(/Paste ChatGPT/),{target:{value:JSON.stringify(suggestion)}});
 fireEvent.click(within(form).getByRole('button',{name:'Review ChatGPT suggestion'}));
 const apply=await within(form).findByRole('button',{name:'Apply item details'});
 expect(within(form).getByText(/Visible condition: Excellent/)).toBeTruthy();
 expect(within(form).getByRole('link',{name:'Check retailer source'}).getAttribute('href')).toBe(suggestion.retail_source_url);
 fireEvent.click(apply);
 expect((within(form).getByLabelText('Clothing type') as HTMLSelectElement).value).toBe('Jeans');
 expect((within(form).getByLabelText('Colour') as HTMLSelectElement).value).toBe('Blue');
 expect((within(form).getByLabelText('Material on care label') as HTMLSelectElement).value).toBe(sample.mode);
 expect((within(form).getByLabelText('Original retail price (AED)') as HTMLInputElement).value).toBe('350');
 expect((within(form).getByLabelText('Retail price source') as HTMLSelectElement).value).toBe('exact');
 expect((within(form).getByLabelText('Asking price (AED, editable)') as HTMLInputElement).value).toBe('50');
 if(sample.materials_unknown){
   expect((within(form).getByRole('checkbox',{name:'Composition cannot be read / No label'}) as HTMLInputElement).checked).toBe(true);
   expect(within(form).queryByLabelText('Material 1')).toBeNull();
 }else if(sample.mode==='blend'){
   expect((within(form).getByLabelText('Material 1') as HTMLSelectElement).value).toBe('Cotton');
   expect((within(form).getAllByLabelText('%')[0] as HTMLInputElement).value).toBe('98');
 }
 fireEvent.submit(form.querySelector('form')!);
 await waitFor(()=>expect(fetchMock.mock.calls.some(([url])=>url==='/api/items')).toBe(true));
 const call=fetchMock.mock.calls.find(([url])=>url==='/api/items')!;
 expect(JSON.parse(call[1].body)).toMatchObject({materials:sample.materials,materials_unknown:sample.materials_unknown,original_retail_fils:35000,
   asking_price_minor:5000,location:'Sustainability Hub',cause_id:'cause-1',condition:'excellent',colour:'Blue',title_part:'Jeans'});
});

test('the top sorting cards open bags and sorting defaults to clothes with the original bag locked',async()=>{
 setup();render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Being sorted/}));
 expect(screen.queryByRole('button',{name:/On the way/})).toBeNull();
 const picker=await screen.findByRole('dialog',{name:'Choose a donation bag'});
 expect(within(picker).getByText('BAG-ORIGINAL')).toBeTruthy();
 fireEvent.click(within(picker).getByRole('button',{name:/Open manually/}));
 fireEvent.click(within(await screen.findByRole('dialog',{name:'BAG-ORIGINAL'})).getByRole('button',{name:'Sort an item'}));
 const form=await screen.findByRole('dialog',{name:'Sort an item'});
 const bag=within(form).getByLabelText('Original donation bag *') as HTMLSelectElement;
 expect(bag.value).toBe('bag-1');expect(bag.disabled).toBe(true);
 const type=within(form).getByLabelText('Item type *') as HTMLSelectElement;
 expect(type.value).toBe('clothing');
 for(const name of ['Clothes','Books','Jewellery','Ornaments','Shoes'])expect(within(type).getByRole('option',{name})).toBeTruthy();
 for(const name of ['Toys','Hats','Other'])expect(within(type).queryByRole('option',{name})).toBeNull();
 expect(within(form).getByText(/Original Donor/)).toBeTruthy();
 expect(within(form).getByRole('button',{name:'Take photos'})).toBeTruthy();
 fireEvent.change(within(form).getByLabelText('Clothing type'),{target:{value:'Shirt'}});
 fireEvent.change(within(form).getByLabelText('Colour'),{target:{value:'Blue'}});
 expect(within(form).getByText('Blue Shirt')).toBeTruthy();
 fireEvent.change(within(form).getByLabelText('Original retail price (AED)'),{target:{value:'350'}});
 expect((within(form).getByLabelText('Asking price (AED, editable)') as HTMLInputElement).value).toBe('50');
 fireEvent.click(within(form).getByRole('button',{name:'Donate'}));
 expect(within(form).getByLabelText('Donation recipient *')).toBeTruthy();
 fireEvent.click(within(form).getByRole('button',{name:'Recycle'}));
 expect(within(form).getByLabelText('Items in this recycling batch')).toBeTruthy();
 expect(within(form).getByLabelText('Recycling weight (kg)')).toBeTruthy();
 expect(within(form).getByLabelText('Recycling route *')).toBeTruthy();
 fireEvent.click(within(form).getByRole('button',{name:'Wash'}));
 expect(within(type).queryByRole('option',{name:'Toys'})).toBeNull();
 fireEvent.change(type,{target:{value:'shoes'}});
 fireEvent.click(within(form).getByRole('button',{name:'Re-sale'}));
 expect(type.value).toBe('shoes');
});

test('inventory previews only the labels selected from matching items',async()=>{
 const {data}=setup();
 const sample={donation_id:'bag-1',category:'Re-sale',item_type:'book',title:'Donated book',status:'available',details:{},location:'Shelf',created_at:'2026-11-13T21:00:00Z'};
 data.items.push(
   {...sample,id:'item-1',reference:'ITM-FIRST'},
   {...sample,id:'item-2',reference:'ITM-SECOND'},
   {...sample,id:'item-3',reference:'ITM-SOLD',status:'sold'},
   {...sample,id:'item-4',reference:'ITM-EARLIER',created_at:'2026-11-12T21:00:00Z'},
   {...sample,id:'item-5',reference:'ITM-OTHER',donation_id:'another-bag'},
 );
 render(<App/>);
 await screen.findByRole('button',{name:/Being sorted/});
 fireEvent.click(screen.getAllByRole('button',{name:'Inventory'})[0]);
 fireEvent.change(screen.getByLabelText('Donor'),{target:{value:'donor-1'}});
 fireEvent.change(screen.getByLabelText('Date added from'),{target:{value:'2026-11-14'}});
 fireEvent.change(screen.getByLabelText('Item type'),{target:{value:'book'}});
 fireEvent.change(screen.getByLabelText('Status'),{target:{value:'available'}});
 fireEvent.click(screen.getByRole('button',{name:'Select filtered labels'}));
 fireEvent.click(screen.getByRole('button',{name:'View QR labels (2)'}));
 expect(screen.getByTitle('Inventory QR label preview').getAttribute('src')).toBe('/api/labels?ids=item-1%2Citem-2');
});

test('scanning the selected incoming bag receives it and selects its sorting workspace',async()=>{
 const {fetchMock}=setup();render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Bags to process/}));
 fireEvent.change(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('combobox',{name:'Bag stage'}),{target:{value:'in_transit'}});
 fireEvent.click(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('button',{name:'Scan this bag'}));
 const scanner=await screen.findByRole('dialog',{name:'Scan a bag or item'});
 fireEvent.change(within(scanner).getByLabelText('Bag / item reference or QR link'),{target:{value:'BAG-SECOND'}});
 fireEvent.click(within(scanner).getByRole('button',{name:'Find record'}));
 await screen.findByText('Processing BAG-SECOND');
 expect(fetchMock.mock.calls.some(([url])=>url==='/api/donations/bag-2/action')).toBe(true);
 expect(screen.getByRole('button',{name:'Sort next item'})).toBeTruthy();
});

test('scanning the wrong bag is rejected before any processing transition',async()=>{
 const {fetchMock}=setup();render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Bags to process/}));
 fireEvent.change(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('combobox',{name:'Bag stage'}),{target:{value:'in_transit'}});
 fireEvent.click(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('button',{name:'Scan this bag'}));
 const scanner=await screen.findByRole('dialog',{name:'Scan a bag or item'});
 fireEvent.change(within(scanner).getByLabelText('Bag / item reference or QR link'),{target:{value:'WRONG'}});
 fireEvent.click(within(scanner).getByRole('button',{name:'Find record'}));
 await screen.findByText(/That label is not the selected donation bag/);
 expect(fetchMock.mock.calls.some(([url])=>url==='/api/donations/bag-2/action')).toBe(false);
});

test('Android native QR scanning selects the bag and native printing uses its exact ID',async()=>{
 setup();
 const printLabels=vi.fn();
 const scanQr=vi.fn((requestId:string)=>queueMicrotask(()=>window.dispatchEvent(new CustomEvent('givingflow:qr',{detail:{requestId,value:'BAG-SECOND'}}))));
 vi.stubGlobal('GivingFlowAndroid',{scanQr,takePhoto:vi.fn(),printLabels});
 render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Bags to process/}));
 fireEvent.change(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('combobox',{name:'Bag stage'}),{target:{value:'in_transit'}});
 fireEvent.click(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByRole('button',{name:'Scan this bag'}));
 fireEvent.click(within(await screen.findByRole('dialog',{name:'Scan a bag or item'})).getByRole('button',{name:/Open camera scanner/}));
 const bag=await screen.findByRole('dialog',{name:'BAG-SECOND'});
 expect(within(bag).queryByRole('button',{name:'Send to warehouse'})).toBeNull();
 expect(scanQr).toHaveBeenCalled();
 fireEvent.click(within(bag).getByRole('button',{name:'View & print QR label'}));
 const preview=screen.getByRole('dialog',{name:'Donation bag QR'});
 expect(within(preview).getByTitle('Donation bag QR label').getAttribute('src')).toBe('/api/labels?ids=bag-2#native');
 fireEvent.click(within(preview).getByRole('button',{name:'Print one label per bag / box'}));
 expect(printLabels).toHaveBeenCalledWith('bag-2');
});

test('active inventory hides completed records and the view controls can show them again',async()=>{
 const {data}=setup();
 for(const [status,title] of [['available','Available shirt'],['sold','Sold shirt'],['donated','Donated shirt'],['disposed','Disposed shirt']])data.items.push({id:status,reference:'ITM-'+status,title,status,category:'Re-sale',item_type:'clothing',donation_id:'bag-1',details:{condition:'good'},location:'Shelf 1',created_at:'2026-11-14T00:00:00Z'});
 render(<App/>);
 await screen.findByRole('button',{name:/Being sorted/});
 fireEvent.click(screen.getAllByRole('button',{name:'Inventory'})[0]);
 expect(screen.getByText('Available shirt')).toBeTruthy();
 for(const title of ['Sold shirt','Donated shirt','Disposed shirt'])expect(screen.queryByText(title)).toBeNull();
 const views=screen.getByRole('group',{name:'Item visibility'});
 fireEvent.click(within(views).getByRole('button',{name:'All items'}));
 expect(screen.getByText('Sold shirt')).toBeTruthy();expect(screen.getByText('Disposed shirt')).toBeTruthy();
 fireEvent.click(within(views).getByRole('button',{name:'Sold items'}));
 expect(screen.getByText('Sold shirt')).toBeTruthy();expect(screen.queryByText('Available shirt')).toBeNull();
 fireEvent.change(screen.getByRole('combobox',{name:'Status'}),{target:{value:'completed'}});
 expect(screen.getByText('Donated shirt')).toBeTruthy();expect(screen.queryByText('Available shirt')).toBeNull();
});

test('sale entry is AED only and the submitted amount uses fils',async()=>{
 const {data,fetchMock}=setup();
 data.items.push({id:'available',version:1,reference:'ITM-AVAILABLE',title:'Available shirt',status:'available',category:'Re-sale',item_type:'clothing',donation_id:'bag-1',details:{condition:'good'},location:'Shelf 1',created_at:'2026-11-14T00:00:00Z'});
 render(<App/>);
 fireEvent.click(await screen.findByRole('button',{name:/Available shirt/}));
 fireEvent.click(within(screen.getByRole('dialog',{name:'Available shirt'})).getByRole('button',{name:'Record sale'}));
 const sale=await screen.findByRole('dialog',{name:'Record a sale'});
 expect(within(sale).queryByRole('combobox',{name:'Currency'})).toBeNull();
 fireEvent.change(within(sale).getByLabelText('Sale price (AED) *'),{target:{value:'17.25'}});
 fireEvent.change(within(sale).getByLabelText('Sale location *'),{target:{value:'The Palm'}});
 fireEvent.click(within(sale).getByRole('button',{name:'Confirm sale'}));
 await waitFor(()=>expect(fetchMock.mock.calls.some(([url])=>url==='/api/items/available/sale')).toBe(true));
 const call=fetchMock.mock.calls.find(([url])=>url==='/api/items/available/sale')!;
 expect(JSON.parse(call[1].body)).toMatchObject({currency:'AED',amount_minor:1725,location:'The Palm'});
});


test('regular users cannot see causes in scanned item details or sorting',async()=>{
 const {data}=setup();
 data.staff.role='user';
 data.items.push({id:'private-item',reference:'ITM-PRIVATE',donation_id:'bag-1',category:'Re-sale',item_type:'book',
   title:'Scanned book',status:'sold',cause_id:'cause-1',details:{},location:'Shop',created_at:'2026-11-14T00:00:00Z'});
 data.sales.push({id:'sale-1',item_id:'private-item',cause_id:'cause-1',amount_minor:1000});
 const originalUrl=window.location.href;
 try{
   window.history.replaceState(null,'','/track/private-item');
   render(<App/>);
   expect(await screen.findByRole('heading',{name:'Scanned book'})).toBeTruthy();
   expect(screen.queryByText('Supporting')).toBeNull();
   expect(screen.queryByText('Community Fund')).toBeNull();
   expect(screen.queryByRole('button',{name:'Causes'})).toBeNull();
   fireEvent.click(screen.getByRole('button',{name:'Close details'}));
   fireEvent.click(screen.getAllByRole('button',{name:'Warehouse'})[0]);
   fireEvent.click(screen.getAllByRole('button',{name:'Sort an item'})[0]);
   fireEvent.click(within(within(await screen.findByRole('dialog',{name:'Choose a donation bag'})).getByText('BAG-ORIGINAL').closest('article')!).getByRole('button',{name:/Open manually/}));
   fireEvent.click(within(await screen.findByRole('dialog',{name:'BAG-ORIGINAL'})).getByRole('button',{name:'Sort an item'}));
   expect(await screen.findByRole('dialog',{name:'Sort an item'})).toBeTruthy();
   expect(screen.queryByLabelText('Supporting cause *')).toBeNull();
   expect(screen.queryByText('Community Fund')).toBeNull();
 }finally{window.history.replaceState(null,'',originalUrl);}
});
