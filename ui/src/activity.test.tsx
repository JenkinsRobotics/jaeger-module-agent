import React from 'react';
import {render, screen, cleanup} from '@testing-library/react';
import {afterEach, expect, test} from 'vitest';
import {Activity} from './Activity';
afterEach(cleanup);
test('activity nests arguments and failed results under their turn and tool',()=>{
  render(<Activity events={[
    {request_id:'a',event:'user',text:'Read the sensor'},
    {request_id:'a',event:'model_step',text:'Model round 1'},
    {request_id:'a',event:'tool',text:'sensor',data:{phase:'start',detail:'{"arguments":{"id":1}}'}},
    {request_id:'a',event:'tool',text:'sensor',data:{phase:'result',detail:'{"ok":false,"error":"offline"}'}},
    {request_id:'a',event:'done'},
  ]}/>);
  const request=screen.getByText('Read the sensor').closest('details')!;
  const tool=screen.getByText('Tool · sensor').closest('details')!;
  expect(request.contains(tool)).toBe(true);
  expect(tool.textContent).toContain('failed');
  expect(tool.textContent).toContain('Arguments');
  expect(tool.textContent).toContain('offline');
  expect(screen.getByText('Finished')).toBeTruthy();
});
