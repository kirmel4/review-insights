from scripts import evaluate_blind_agents, evaluate_blind_models, evaluate_topics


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


def test_blinded_model_comparison_replays_verified_answers(capsys):
    evaluate_blind_models.main([])
    output = capsys.readouterr().out
    assert '"model": "gpt-6.1-sol"' in output
    assert '"model": "gpt-6.1-terra"' in output
    assert output.count('"f1": 1.0') >= 2


def test_blinded_agent_comparison_replays_verified_answers(capsys):
    evaluate_blind_agents.main([])
    output = capsys.readouterr().out
    assert '"calls": 1' in output
    assert '"calls": 3' in output
    assert output.count('"f1": 1.0') == 2
