import csv
import sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def verify_samples(page):
    def click(action):
        page.locator(f'button[onclick*="sample{action}("]:visible').click()

    def search(name):
        page.locator('#searchCondition').select_option('1')
        page.locator('#searchKeyword').fill(name)
        with page.expect_navigation(wait_until='domcontentloaded') as navigation:
            click('Search')
        response = navigation.value
        assert response.status == 200 and urlsplit(response.url).path == '/egovSampleList.do'
        expect(page.locator('#searchKeyword')).to_have_value(name)

    name = '호환성 점검'
    row = page.locator('tbody tr:visible').filter(has_text=name)
    expect(page.locator('tbody:visible').filter(has_text='SAMPLE-00114')).to_have_count(1)
    click('Create')
    page.locator('#name').fill(name)
    page.locator('#useYn').select_option('Y')
    page.locator('#description').fill('최초 등록')
    page.locator('#regUser').fill('tester')
    click('Add')
    expect(row).to_contain_text('최초 등록')
    search(name)
    expect(row).to_have_count(1)
    expect(page.locator('tbody:visible')).not_to_contain_text('Runtime Environment')
    row.get_by_text(name, exact=True).click()
    expect(page.locator('#description')).to_have_value('최초 등록')
    key = page.locator('#id').input_value()
    assert key and key.startswith('SAMPLE-'), key
    page.locator('#description').fill('수정 완료')
    click('Update')
    expect(row).to_contain_text('수정 완료')
    expect(row).to_contain_text(key)
    row.get_by_text(name, exact=True).click()
    expect(page.locator('#description')).to_have_value('수정 완료')
    click('Delete')
    expect(page.locator('#searchKeyword:visible')).to_be_visible()
    search(name)
    expect(row).to_have_count(0)
    search('Runtime Environment')
    expect(page.locator('tbody:visible')).to_contain_text('SAMPLE-00114')
    print(f'{app}: Chrome verified create, search, detail, update and delete ({key})')


def verify_batch(page, source):
    job, credits = {
        'db': ('mybatisToDelimitedJob', [100050] * 4),
        'file': ('delimitedToDelimitedJob', [10, 20, 30, 40]),
    }[source]
    page.locator(f'input[name="jobName"][value="{job}"]').check()
    page.locator('#listForm button[type="submit"]').click()
    expect(page).to_have_url('http://127.0.0.1:8080/batchRun.do')
    expect(page.get_by_role('cell', name=job, exact=True)).to_be_visible()
    job_result = page.locator('tr:has(td > b)').filter(has_text='종료시 상태(exitStatus)')
    expect(job_result.locator('td').last).to_have_text('COMPLETED')
    steps = page.locator('table:has(th:text-is("Read Count"))')
    expect(steps).to_be_visible()
    columns = steps.locator('th').all_text_contents()
    cells = steps.locator('td').all_text_contents()
    step = dict(zip(columns, cells, strict=True))
    assert step['Read Count'] == step['Write Count'] == '4', step
    assert step['Total Skip Count'] == step['Rollback Count'] == '0', step
    assert step['종료시 상태(exitStatus)'] == 'COMPLETED', step
    with Path('target/outputs/csvOutput.csv').open(encoding='utf-8', newline='') as stream:
        rows = [(customer, Decimal(credit)) for customer, credit in csv.reader(stream)]
    expected = [(f'customer{i}', value + 5) for i, value in enumerate(credits, 1)]
    assert rows == expected, rows
    print(f'{app}: Chrome verified {job} COMPLETED, {len(rows)} CSV credits increased by 5')


app = sys.argv[1]
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel='chrome')
    page = browser.new_page(locale='ko-KR', viewport={'width': 1440, 'height': 1024})
    page.set_default_timeout(12000)
    page.on('dialog', lambda dialog: dialog.accept())
    page.on('pageerror', lambda error: print(f'Page error: {error}'))
    try:
        batch = app.startswith('egovframe-boot-batch-')
        path = '/batchList.do' if batch else '/'
        response = page.goto('http://127.0.0.1:8080' + path)
        assert response.status == 200, response.status
        if batch:
            verify_batch(page, app.split('-')[-2])
        else:
            verify_samples(page)
    finally:
        page.screenshot(path=f'../{app}.png')
        browser.close()
