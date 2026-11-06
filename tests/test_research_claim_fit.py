from llamawatch.research.pipeline import names, numbers, grounded


def test_model_codes_are_names_not_numbers():
    s = "The RTX 3090 costs about 1,300 dollars, 45% of a used RTX 4090."
    assert names(s) == {"rtx3090", "rtx4090"}
    assert numbers(s) == {"1300", "45"}


def test_units_stay_numbers():
    s = "It uses 170W and runs a 70B model with 128GB, 4K screen"
    assert names(s) == set()
    assert {"170", "70", "128"} <= numbers(s)


def test_codes_without_space():
    assert names("NVIDIA H100 and A6000, Ryzen 7950X, GTX-1080") == {"h100", "a6000", "7950x", "gtx1080"}


def test_product_code_no_longer_flags_missing_number():
    claim = "A used RTX 4090 has 24 GB of VRAM"
    quote = "The RTX 4090 ships with 24GB of GDDR6X"
    assert grounded(numbers(claim), quote) == set()


def test_currency_swap_flagged():
    from llamawatch.research.pipeline import currency_swaps
    assert currency_swaps("costs £1,314 a year", "that is $1,314/user/year") == {"£1,314"}
    assert currency_swaps("costs $1,314", "$1,314 per user") == set()
    assert currency_swaps("about £5", "no price given") == set()
