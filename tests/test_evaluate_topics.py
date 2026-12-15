from scripts import evaluate_topics


def test_committed_topic_evaluation_replays_without_model(capsys):
    assert evaluate_topics.main([]) == 0
    output = capsys.readouterr().out
    assert '"case_count": 18' in output
    assert '"expected_pairs": 24' in output


def test_pair_metrics_counts_false_pairs():
    metrics = evaluate_topics.pair_metrics({("a", "b"), ("a", "c")}, {("a", "b"), ("b", "c")})
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 0.5
    assert metrics["f1"] == 0.5
