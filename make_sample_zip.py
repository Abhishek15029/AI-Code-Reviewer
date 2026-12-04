import zipfile

calculator_code = '''API_SECRET = "sk-live-998877"  # Security issue

def apply_discount(price, discount_pct):
    return price - (price * discount_pct / 100)

def split_bill(total, people):
    return total / people
'''

main_code = '''from calculator import apply_discount, split_bill

if __name__ == "__main__":
    final = apply_discount(1000, 10)
    print("Per person:", split_bill(final, 0))
'''

with zipfile.ZipFile("sample_buggy_project.zip", "w") as zf:
    zf.writestr("calculator.py", calculator_code)
    zf.writestr("main.py", main_code)

print("Created sample_buggy_project.zip!")