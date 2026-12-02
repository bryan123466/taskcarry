"""Synthetic plain-file experience lifecycle; never opens a production project."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from taskcarry.api import invoke
from taskcarry.core import Core
from taskcarry.worker_channel import Caller


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='validation/local/conditional-experience-example')
    args = parser.parse_args()
    output = (ROOT / args.output).resolve()
    if not output.is_relative_to((ROOT/'validation/local').resolve()) or output.exists():
        raise ValueError('Use a new directory under validation/local; existing output is preserved')
    output.mkdir(parents=True)
    control, workspace = output/'control', output/'writer'
    workspace.mkdir()
    invoke(control, 'init', {'name':'Synthetic revision workshop'})
    invoke(control, 'task', {'task_id':'copy', 'title':'Synthetic document', 'workstream':'writer'})
    project_id = Core(control).source()['source_id']
    base = {'contract_version':1, 'project_id':project_id, 'revision':1}
    def write(action, args, caller=None):
        plan = invoke(control,action,{'mode':'plan',**args},caller=caller)
        return invoke(control,action,{'mode':'execute','plan_id':plan['plan_id']},caller=caller)
    write('worker_binding',{'expected_revision':0,'record':{**base,'binding_id':'writer','role':'worker',
        'state':'active','read_project_shared':True,'share_project':True,'assignments':[{
            'task_id':'copy','workspace_id':'writer','write_actions':['handback','experience_note','experience_feedback']}]},
        'workspaces':[{'workspace_id':'writer','path':str(workspace)}]})
    caller = Caller('writer','worker',project_id)
    (workspace/'observations.md').write_text('Synthetic work: same document revision; a separate alternative also exists.',encoding='utf-8')
    source = write('source_share',{'reference_id':'observations','task_id':'copy','workspace_id':'writer',
        'path':'observations.md','visibility':'project','expected_revision':0},caller)['reference']
    note = {**base,'experience_id':'document-identity','owner_binding_id':'writer','task_id':'copy','workspace_id':'writer',
        'scope':'task','state':'active','problem':'Continue a revised document','suggestion':'Keep the same shared identity.',
        'applies_when':[{'key':'work','equals':'revision'}],'exclusions':[],'reevaluate_when':[],
        'evidence_refs':[source],'change_reason':'First synthetic observation'}
    write('experience_note',{'record':note,'expected_revision':0},caller)
    context = [{'key':'work','value':'revision','source':source},{'key':'alternative','value':'no','source':source}]
    def query(values): return invoke(control,'experience_query',{'task_id':'copy','context':values},caller=caller)
    initial=query(context)
    write('experience_feedback',{'expected_revision':0,'record':{**base,'feedback_id':'counterexample',
        'owner_binding_id':'writer','task_id':'copy','workspace_id':'writer','experience_id':'document-identity',
        'note_revision':1,'outcome':'corrected','summary':'A coexisting alternative must retain its own identity.',
        'evidence_refs':[source],'change_reason':'Synthetic exception'}},caller)
    warned=query(context)
    write('experience_note',{'expected_revision':1,'record':{**note,'revision':2,
        'exclusions':[{'key':'alternative','equals':'yes'}],'change_reason':'Limit the rule to one continuing artifact'}},caller)
    revised=query(context)
    alternative=query([{**c,'value':'yes'} if c['key']=='alternative' else c for c in context])
    # A found lesson can lack a current recheck value; ordinary work remains active.
    write('experience_note',{'expected_revision':2,'record':{**note,'revision':3,
        'exclusions':[{'key':'alternative','equals':'yes'}],
        'reevaluate_when':[{'key':'editing','equals':'parallel'}],
        'change_reason':'A known parallel-editing boundary needs a current observation'}},caller)
    missing_recheck=query(context)
    assert missing_recheck['items'][0]['applicability']=='unknown'
    assert missing_recheck['items'][0]['missing_condition_groups']==['reevaluate_when']
    history=invoke(control,'experience_query',{'section':'history','experience_id':'document-identity'},caller=caller)
    assert [p['items'][0]['applicability'] for p in (initial,warned,revised,alternative)] == [
        'candidate','review_required','candidate','not_applicable']
    assert Core(control)._task('copy')['state']=='active'
    result={'synthetic':True,'initial':initial,'counterexample':warned,'revised':revised,
            'alternative':alternative,'missing_recheck':missing_recheck,
            'history':history,'original_task_state':'active'}
    (output/'RESULTS.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'result':str(output/'RESULTS.json'),'verified':True,'task_continues':True}))


if __name__=='__main__': main()
