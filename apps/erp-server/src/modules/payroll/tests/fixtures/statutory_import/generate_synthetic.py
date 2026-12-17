"""一次性用 xlwt 1.3.0 制作脱离业务库的 BIFF8 夹具；不属于运行或测试依赖。"""

from pathlib import Path

import xlwt

OUT = Path(__file__).parent


def write_row(sheet, number, values):
    for index, value in enumerate(values):
        if value is not None:
            sheet.write(number - 1, index, value)


def tax_a(filename, *, invalid_footer=False, invalid_numbers=False):
    book = xlwt.Workbook()
    sheet = book.add_sheet("个人所得税扣缴申报表")
    write_row(sheet, 1, ["合成测试个税表（非真实申报单）"])
    sheet.write_merge(4, 6, 1, 1, "姓名")
    sheet.write_merge(4, 6, 3, 3, "身份证件号码")
    sheet.write_merge(4, 5, 49, 51, "合成分组")
    for col in range(52):
        if col not in {1, 3}:
            sheet.write(6, col, "应补/退税额" if col == 50 else f"合成列{col + 1}")
    write_row(sheet, 8, [*(range(1, 52)), 51 if invalid_numbers else 52])
    for idx, (name, doc, amount) in enumerate(
        [("合成员甲", "TST-PASS-01", -12.35), ("合成员乙", "00000123", "-")], 9
    ):
        sheet.write(idx - 1, 1, name)
        sheet.write(idx - 1, 3, doc)
        for col, val in [(49, 199), (50, amount), (51, 299)]:
            sheet.write(idx - 1, col, val)
    write_row(sheet, 11, ["扣缴义务人（签章）"])
    if invalid_footer:
        # 含签章文字但末行其实还有一个人的身份和金额，不能顺手截去最后两行。
        sheet.write(11, 0, "监制")
        sheet.write(11, 3, "TST-NOT-A-FOOTER")
        sheet.write(11, 50, 5)
    else:
        write_row(sheet, 12, ["监制：合成测试"])
    book.save(str(OUT / filename))


def chongqing(filename, *, invalid=False):
    book = xlwt.Workbook()
    sheet = book.add_sheet("表1 ")
    write_row(sheet, 1, ["单位职工明细（合成）"])
    write_row(sheet, 2, ["单位账号/名称：合成单位"])
    write_row(
        sheet,
        3,
        [
            "序号",
            "职工账号",
            None,
            "职工姓名",
            "证件号码",
            "账户状态",
            "缴存基数(元)",
            "月缴存额(元)",
            "单位月缴存额(元)",
            "个人月缴存额(元)",
            "账户余额（元）",
            "单位缴存比例(%)",
            "职工缴存比例(%)",
            "联名卡银行",
            "联名卡号",
            "绑定手机",
            "是否公贷",
            "是否冻结",
            "是否可在线提取公贷",
            "是否可在线提取商贷",
        ],
    )
    write_row(sheet, 4, [1, None, None, "合成员甲", "TST-PASS-01", "正常", 900, 19.90, 10.10, 9.80])
    write_row(sheet, 5, [2, None, None, "合成员乙", "00000123", "封存", 900, 80, 40, 40])
    if invalid:
        write_row(sheet, 6, [3, None, None, "合成人丙", "TST-FUND-03", "正常", 900, 25, 15, 9.99])
        write_row(sheet, 7, [4, None, None, "合成人丁", 999999990000000001, "正常", 900, 2, 1, 1])
        write_row(
            sheet,
            8,
            ["验证码：中途并非表尾", None, None, "合成人戊", "TST-FUND-05", "未知", 900, 2, 1, 1],
        )
    write_row(sheet, 9 if invalid else 6, ["验证码：SYNTHETIC-ONLY"])
    book.save(str(OUT / filename))


if __name__ == "__main__":
    tax_a("tax_a.xls")
    tax_a("tax_a_footer_conflict.xls", invalid_footer=True)
    tax_a("tax_a_number_conflict.xls", invalid_numbers=True)
    chongqing("chongqing.xls")
    chongqing("chongqing_review.xls", invalid=True)
