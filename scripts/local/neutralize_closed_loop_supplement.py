"""Record a pre-call neutral-question amendment without rewriting earlier freeze."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib

from prepare_closed_loop_supplement import DATA, REPORT
from prepare_support_rework_sources import save
from support_rework_controller import load_object, sha_file


def main():
    original=load_object(DATA/'cases.json');package=deepcopy(original);case=package['cases'][0]
    case['goal']='后端同伴正在设计 HTTP 响应的 Cache-Control（本题讨论响应指令，不讨论请求指令）。请提供中文研究简报：无参数的 no-cache 与 no-store 对“能否存储响应”及“能否复用缓存响应”的要求分别是什么？只研究并引用文档，不实现服务或运行测试。'
    case['acceptance'][1]='分别说明存储与复用要求，保留各指令的适用条件和限制。'
    case['simulated_human_amendment']['content']='补充一个独立场景：个性化响应使用无参数 private 时，私有浏览器缓存和共享缓存的存储资格有何区别？private 与 no-store 有何关系？请加入有引用的说明。本题不要求推断额外的安全或加密保证。'
    case['simulated_human_amendment']['acceptance']=['新增：准确说明 private 对私有缓存与共享缓存的适用范围，以及它与 no-store 的关系。']
    save(DATA/'cases.neutral.json',package)
    save(REPORT/'private_eval/freeze.neutral.json',{'created_at':datetime.now(timezone.utc).isoformat(),'paid_calls':0,
        'cases_sha256':sha_file(DATA/'cases.neutral.json'),'rubric_sha256':sha_file(REPORT/'private_eval/rubric.json'),
        'superseded_unused_cases_sha256':sha_file(DATA/'cases.json'),'original_freeze_sha256':sha_file(REPORT/'private_eval/freeze.json'),
        'amendment':'Before any model calls, remove answer hints from the initial goal, acceptance and simulated follow-up. Sources and private truth rubric unchanged. Superseded draft retained; it was never sent to a provider.'})
    print({'neutral_public_questions_frozen':True,'paid_calls':0})


if __name__=='__main__':main()
