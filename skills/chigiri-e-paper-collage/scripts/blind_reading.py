"""Validate the coordinator's image-bound record of an independent visual reading."""
import case_budget as budget
from artistic_reference import checked
from album_workflow import validate_retry
from assembly_core import asset
from source_workflow import read_json as read, write_json as write


def check_reading(review, *, reference=False):
    reading = review.get('blind_reading')
    if (not isinstance(reading, dict) or not review.get('image_sha256')
            or reading.get('image_sha256') != review['image_sha256']):
        raise ValueError('bind the visual reading to the reviewed image')
    if reading.get('independent') is not True:
        if reading.get('independent') is False and reading.get('unavailable_reason'):
            if reference and review.get('decision') != 'REVISE':
                raise ValueError('a reference without an independent reading cannot receive ACCEPT')
            return None
        raise ValueError('record independent blind reading or the actual availability limitation')
    fields = ('first_impression', 'uncertainty', 'reader_id') if reference else ('first_impression', 'uncertainty')
    if not all(isinstance(reading.get(k), str) and reading[k].strip() for k in fields):
        raise ValueError('record the independent reader’s ' + ', '.join(fields))
    identified = reading.get('identified_as_intended')
    if type(identified) is not bool:
        raise ValueError('compare the independent first impression with the intended subject')
    if not identified and review.get('decision') != 'REVISE':
        raise ValueError('blind reading did not identify the intended subject; repair and read again')
    return identified


def reference_identified(item, review):
    if item['image']['sha256'] != review.get('image_sha256'):
        raise ValueError('reference review stale')
    identified = check_reading(review, reference=True)
    prior = item['request'].get('recognition_repair_of')
    if identified is not None and prior and read(checked(prior))['blind_reading']['reader_id'] == review['blind_reading']['reader_id']:
        raise ValueError('use a fresh independent reader for the corrected reference')
    return identified


def record_miss(root, run, ledger, review, assessment):
    item = ledger['attempts'][-1]
    second_miss = bool(item['request'].get('recognition_repair_of')) and review['blind_reading']['independent']
    reselect = second_miss and not item['request'].get('subject_original')
    status = 'RETRY_REFERENCE'
    if reselect:
        status = 'RESELECT_SUBJECT'
    status = budget.retry_status(run, 'artwork_calls', status)
    if status != 'SELECT_BEST_AVAILABLE' and review['blind_reading']['independent'] is False:
        raise ValueError('an independent reader is required for the reference')
    if status == 'RETRY_REFERENCE':
        validate_retry(item, review)
    item['status'] = 'SUBJECT_REJECTED' if reselect else 'REVISE'
    item['review'] = asset(assessment)
    run['reference_qualification'] = item['status']
    run['status'] = status
    write(root / 'generation-record.json', ledger)
    write(root / 'run.json', run)
    return dict(status=run['status'], reference_qualification=item['status'])

