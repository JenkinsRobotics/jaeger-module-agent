import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {PermissionRules} from './PermissionRules';
import {ApprovalRequests} from './ApprovalRequests';
import {api} from '../api';
vi.mock('../api',()=>({api:vi.fn()}));
afterEach(()=>{cleanup();vi.clearAllMocks();});
it('lists standing rules and revokes one',async()=>{
 let rules=[{id:'a1',pattern:'shell.run_shell:git',label:'git commands in the terminal',created_at:1}];
 vi.mocked(api).mockImplementation(async(path,body)=>{
  if(path==='/api/permissions/rules/revoke'){expect(body).toEqual({id:'a1'});rules=[];return {ok:true};}
  return {rules};
 });
 render(<PermissionRules/>);
 await screen.findByText('git commands in the terminal');
 fireEvent.click(screen.getByRole('button',{name:'Revoke'}));
 await screen.findByText('Nothing is always allowed.');
 expect(screen.queryByRole('button',{name:'Revoke'})).toBeNull();
});
it('offers Always allow only when the request can become a rule',async()=>{
 const row={id:'r1',operation:'run_shell',skill:'shell',summary:'{"command":"git status"}',tier:'PRIVILEGED',expires_at:0};
 let pending=[{...row,always:''}];
 vi.mocked(api).mockImplementation(async()=>({pending}));
 const first=render(<ApprovalRequests/>);
 await screen.findByRole('button',{name:'Approve once'});
 expect(screen.queryByRole('button',{name:'Always allow'})).toBeNull();
 first.unmount();
 pending=[{...row,always:'git commands in the terminal'}];
 render(<ApprovalRequests/>);
 fireEvent.click(await screen.findByRole('button',{name:'Always allow'}));
 await waitFor(()=>expect(api).toHaveBeenCalledWith('/api/permissions/answer',{id:'r1',approved:true,always:true}));
});
